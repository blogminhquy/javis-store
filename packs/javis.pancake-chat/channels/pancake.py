"""Pancake inbox channel: the chats of one Pancake page (pages.fm) land in the Javis inbox, and a Javis bot answers them.

Why Pancake. Pancake already joins Shopee, TikTok Shop, Lazada, TikTok, LINE and more into one inbox for Vietnamese
shops, through each marketplace's official seller API. Those marketplaces do not open chat to small apps (Shopee's
seller chat API and TikTok Shop's customer service API both need an approved partner app), so going through the shop's
own Pancake account is the practical way in. One page in Pancake is one channel account here.

How messages arrive: Javis ASKS Pancake every few seconds (the conversation list, then the new messages of each chat
that changed). Pancake also offers webhooks, but each page with webhooks takes one more paid connection slot of the
Pancake plan and needs a public https address; polling needs neither, so it works on a home machine too.

What is sent where: only to https://pages.fm, with the page's own Page Access Token in the query string (Pancake's API
reads it there, there is no header). The token never goes into a log or an error message.

API used (Pancake public OpenAPI, https://developer.pancake.biz/openapi/openapi.yaml):
  GET  /api/public_api/v2/pages/{page_id}/conversations?type=INBOX&order_by=updated_at   latest 60 chats
  GET  /api/public_api/v1/pages/{page_id}/conversations/{id}/messages                    30 newest messages
  POST /api/public_api/v1/pages/{page_id}/conversations/{id}/messages {action: reply_inbox, message}
  POST /api/public_api/v1/pages/{page_id}/upload_contents (multipart "file") -> content id, then
       reply_inbox {content_ids: [id]}. `message` and `content_ids` never go in the same call (Pancake answers 500).
  POST .../conversations/{id}/messages {action: reply_comment, message_id, message[, content_ids]}   under a comment
  GET  /api/public_api/v1/pages/{page_id}/posts?post_ids=<id>                                     a comment's post

Comments (1.3.0). Pancake keeps one conversation per top-level comment under a post (id `{post}_{comment}`, type
COMMENT), with the replies under it. Each one is a Javis comment thread `cmt:<Pancake conversation id>`
(`COMMENT_CHAT_PREFIX`, which a Javis OS that knows pack comment threads files under Comments, with the post card on
top). The account's comment mode (`comments` in its meta) decides what happens: "off" (not read), "inbox" (shown in
the inbox, the owner answers; the default), "reply" (the bot answers too, publicly, under the comment). A reply goes
out as `reply_comment` under the comment it answers: the bot's under the comment it read, the owner's under the one
they pressed Reply on, else under the newest comment of the thread.

Webhook (1.3.0, optional). Pancake can POST every new message to a public https address (one more paid connection
slot per page). Its payload carries no signature, so it is only a wake-up call: the address holds a secret
(`/ext/pancake-inbox/webhook?k=<secret>`), a call with the right secret makes the page's poller look right away, and
what it reads comes from the API with the page's own token, as always. Nothing in the payload is trusted. While
webhooks keep arriving the poller only looks every two minutes on its own (in case Pancake stops sending, it
suspends a webhook after many failed calls); with no webhook it keeps its normal pace. Nothing to switch on in Javis.
"""
from __future__ import annotations

import asyncio
import hashlib
import html
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import httpx

import localefmt
from bot_gateway import HangLuot, parse_chat_ids, ten_tool, with_trace
from channels import KenhSpec

try:
    import bot_delivery          # Javis OS that marks in the inbox which answers did not reach the customer
except ImportError:              # an older one: the failure is on the bot card and in the log only
    bot_delivery = None

CHANNEL = "pancake"
PLUGIN_SLUG = "pancake-inbox"      # the pack's plugin: the "Check page" route of the account form

# The network behind a page, read from the prefix of its id (the `Page.id` table of Pancake's OpenAPI; no prefix and
# digits only is a Facebook Page). Longest prefixes first, so "tts_" is never read as "tt_".
_PREFIX_NETWORK = (
    ("waba_", "whatsapp"), ("igo_", "instagram"), ("tlb_", "telegram"), ("ttm_", "tiktok"),
    ("tts_", "tiktok_shop"), ("spo_", "shopee"), ("lzd_", "lazada"), ("pzl_", "zalo"), ("web_", "webchat"),
    ("ggl_", "google"), ("th_", "threads"), ("wa_", "whatsapp"), ("zl_", "zalo"), ("tl_", "telegram"),
    ("ln_", "line"), ("yt_", "youtube"), ("tt_", "tiktok"), ("tk_", "tokopedia"), ("ml_", "mercadolibre"),
    ("ab_", "airbnb"), ("bk_", "booking"), ("em_", "email"),
)
NETWORK_NAMES = {
    "facebook": "Facebook", "instagram": "Instagram", "threads": "Threads", "whatsapp": "WhatsApp", "zalo": "Zalo",
    "telegram": "Telegram", "line": "LINE", "youtube": "YouTube", "webchat": "Web chat", "tiktok": "TikTok",
    "tiktok_shop": "TikTok Shop", "shopee": "Shopee", "lazada": "Lazada", "tokopedia": "Tokopedia",
    "mercadolibre": "Mercado Libre", "airbnb": "Airbnb", "booking": "Booking.com", "google": "Google",
    "email": "Email",
}

POLL_DEFAULT = 10           # seconds between two looks at the page
POLL_MIN, POLL_MAX = 5, 120
MAX_CHATS_PER_POLL = 15     # chats read per look; the rest wait for the next one (they are still newer than the mark)
MAX_SEEN = 3000             # message ids remembered per page, so a restart never answers a message twice
MAX_MARKS = 600             # chats whose last-read time is remembered
MAX_TEXT = 1800             # characters per message sent; a longer answer goes out as several
MAX_FILE_MB = 25            # Pancake takes up to 30 MB on Shopee, less elsewhere
MAX_DOWNLOAD_MB = 20
SENT_MEMORY_S = 900         # message ids and files
TEXT_ECHO_S = 120
LATE_SYNC_S = 300           # a message may reach Pancake this long after a newer one (see `_read_chat`)
SEND_TRIES = 3              # tries of one message when Pancake fails for a moment
SEND_WAIT_S = 2.0           # wait before a second try, doubled for the third
LOOK_WAITS_S = (3.0, 5.0)   # after a send that broke off: the waits before each look for it in the chat
MAX_COMMENT = 1000          # characters of one reply under a comment (a comment answer is never split into several)
MAX_POST_TEXT = 300
MAX_POSTS_CACHED = 200

# Comment threads (see the module docstring). Javis OS reads the prefix; an older Javis shows them as plain chats.
COMMENT_CHAT_PREFIX = "cmt:"
COMMENT_MODES = ("off", "inbox", "reply")
COMMENT_MODE_DEFAULT = "inbox"

# Webhook (see the module docstring).
WEBHOOK_ROUTE = "webhook"
WEBHOOK_PATH = "/ext/" + PLUGIN_SLUG + "/" + WEBHOOK_ROUTE   # shown on the form through `webhook_info`
WEBHOOK_LIVE_S = 1800       # a webhook seen this recently means Pancake is sending them
WEBHOOK_FALLBACK_S = 120    # how often the poller still looks by itself while webhooks arrive
WEBHOOK_SETTLE_S = 1.0      # wait after a wake-up so a burst of events becomes one look

_PAGE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_:.\-]{0,99}$")

SPEC = KenhSpec(
    id=CHANNEL, nhan="Pancake", kind="bot", mau="#1D6CF2",
    lay_token=("Trong Pancake (pages.fm), mở page rồi vào Cài đặt, Công cụ: chép Page ID và Page Access Token "
               "(đã có token thì đừng tạo lại). Dán vào hai ô dưới, bấm Kiểm tra page."),
    tom_tat=("Hộp thư Shopee, TikTok Shop, Lazada, TikTok, LINE... qua tài khoản Pancake của shop. Mỗi page một tài "
             "khoản, hỗ trợ cả nhóm Zalo."),
    nang_luc={"nhom": True, "gui_chu": True, "gui_file": True},
    en={
        "lay_token": ("In Pancake (pages.fm), open the page, then Settings, Tools: copy the Page ID and the Page Access "
                      "Token (if the page already has a token, do not create a new one). Paste both below and press "
                      "Check page."),
        "tom_tat": ("Shopee, TikTok Shop, Lazada, TikTok, LINE... inboxes through the shop's Pancake account. One page "
                    "per account, including Zalo groups."),
    },
    logo_svg=('<circle cx="11" cy="12" r="10" fill="#1D6CF2"/><circle cx="11" cy="12" r="4.2" fill="#fff"/>'
              '<path d="M11 10.2h13v3.6H11z" fill="#fff"/><path d="M16.4 12l6.1-3.1v6.2z" fill="#1D6CF2"/>'
              '<path d="M5.6 9.3a6.2 6.2 0 0 1 3-3.4" stroke="#fff" stroke-width="1.6" stroke-linecap="round" '
              'fill="none" opacity="0.85"/>'),
)

# Each page is polled on its own (a webhook only makes it look sooner), so one bot can serve many pages.
MAX_ACCOUNTS_PER_BOT = 50
PUBLIC_META = ("network", "page_id")


def _load_network_logos() -> dict:
    """Logos and names of the networks this channel reaches (`network_logos.json` next to this file), which the inbox
    draws on each chat once Javis reads `NETWORK_LOGOS` (blogminhquy/javis-os#1999); an older Javis ignores the
    attribute. A missing or broken file only costs the logos."""
    try:
        d = json.loads(Path(__file__).with_name("network_logos.json").read_text(encoding="utf-8"))
        return {k: v for k, v in d.items() if not k.startswith("_") and isinstance(v, dict)}
    except (OSError, ValueError):
        return {}


NETWORK_LOGOS = _load_network_logos()

# The account form. Page ID and token are typed (or pasted from Pancake's Tools settings); "Check page" asks Pancake
# whether they work and which network the page is on, so the form can warn before a page on a network a core channel
# already answers (a Facebook Page also connected through Messenger would be answered twice).
TOKEN_FORM = {
    "fields": [
        {"key": "page_id", "type": "text", "required": True, "initial": "external_id",
         "label": {"vi": "Page ID", "en": "Page ID"},
         "hint": {"vi": "Dán luôn link page trên pages.fm cũng được, Javis tự lấy Page ID. Page Shopee bắt đầu bằng "
                        "spo_, TikTok Shop bằng tts_, Lazada bằng lzd_.",
                  "en": "You can paste the page's pages.fm link as it is: Javis takes the Page ID from it. A Shopee "
                        "page starts with spo_, TikTok Shop with tts_, Lazada with lzd_."}},
        {"key": "page_access_token", "type": "password", "required": True,
         "label": {"vi": "Page Access Token", "en": "Page Access Token"},
         "hint": {"vi": "Cài đặt, Công cụ của page trên Pancake. Token không hết hạn. Đã có token thì chép lại, đừng "
                        "bấm tạo mới: token mới làm hỏng các ứng dụng khác đang dùng token cũ.",
                  "en": "The page's Settings, Tools in Pancake. It does not expire. If the page already has one, copy "
                        "it: creating a new one breaks other apps using the old one."}},
        {"key": "page", "type": "select", "required": True, "send": False, "initial": "external_id",
         "label": {"vi": "Page", "en": "Page"},
         "options": {"url": "/ext/" + PLUGIN_SLUG + "/check", "from": ["page_id", "page_access_token"],
                     "list": "pages", "value": "id", "label": "{name}", "network": "network",
                     "auto_single": True, "button": {"vi": "Kiểm tra page", "en": "Check page"},
                     "empty": {"vi": "Bấm Kiểm tra page", "en": "Press Check page"}}},
    ],
}

_API_DEFAULT = "https://pages.fm/api/public_api"


def _api_root() -> str:
    """https://pages.fm, or a loopback fake API for tests: never any other host, so a misconfigured environment can
    never send a page token elsewhere."""
    o = str(os.environ.get("JAVIS_PANCAKE_API") or "").strip().rstrip("/")
    if o and re.match(r"^http://(127\.0\.0\.1|localhost)(:\d+)?(/[A-Za-z0-9_./-]*)?$", o):
        return o
    return _API_DEFAULT


# ---- Credentials ------------------------------------------------------------------------
def split_credentials(raw) -> dict:
    """{"page_id", "page_access_token"} from the stored token: the form's JSON, or "<page id> <token>"."""
    d = {}
    if isinstance(raw, dict):
        d = raw
    else:
        s = str(raw or "").strip()
        if s.startswith("{"):
            try:
                v = json.loads(s)
                d = v if isinstance(v, dict) else {}
            except ValueError:
                d = {}
        elif s:
            parts = s.split()
            d = {"page_id": parts[0], "page_access_token": parts[1] if len(parts) > 1 else ""}
    return {"page_id": clean_page_id(d.get("page_id")),
            "page_access_token": str(d.get("page_access_token") or "").strip()}


_PAGE_LINK = re.compile(r"^(?:https?://)?(?:www\.)?pages\.fm/+([^/?#\s]+)", re.I)


def clean_page_id(raw) -> str:
    """The Page ID out of what the owner pasted: the id itself, or the page's link as the browser shows it
    ("https://pages.fm/spo_123/conversations?..." -> "spo_123"). Anything else is returned trimmed, for `_PAGE_ID`
    to judge."""
    s = str(raw or "").strip()
    m = _PAGE_LINK.match(s)
    return m.group(1) if m else s


def dump_credentials(cr: dict) -> str:
    return json.dumps({"page_id": cr["page_id"], "page_access_token": cr["page_access_token"]}, sort_keys=True)


def network_of_page(page_id: str) -> str:
    """The social network of a Pancake page, from its id prefix. "" when the prefix is not one Pancake documents."""
    pid = str(page_id or "").strip()
    low = pid.lower()
    for prefix, net in _PREFIX_NETWORK:
        if low.startswith(prefix):
            return net
    return "facebook" if pid.isdigit() else ""


def network_name(net: str) -> str:
    return NETWORK_NAMES.get(net, net.replace("_", " ").title() if net else "Pancake")


def _missing(cr: dict) -> list:
    out = []
    if not cr["page_id"]:
        out.append("Page ID")
    if not cr["page_access_token"]:
        out.append("Page Access Token")
    return out


def prepare_token(new: str, old=None) -> dict:
    """What the form sent -> the token stored. A changed Page ID is a different page, so an edit cannot repoint an
    account (connect the other page as its own account); an edit may replace the token of the same page."""
    cr = split_credentials(new)
    thieu = _missing(cr)
    if thieu:
        return {"ok": False, "code": "missing_fields",
                "error": localefmt.chu("Còn thiếu: " + ", ".join(thieu), "Missing: " + ", ".join(thieu))}
    if not _PAGE_ID.match(cr["page_id"]):
        return {"ok": False, "code": "invalid_page_id",
                "error": localefmt.chu("Page ID không hợp lệ.", "The Page ID is not valid.")}
    if old is not None:
        before = split_credentials(old)
        if before["page_id"] and before["page_id"] != cr["page_id"]:
            return {"ok": False, "code": "provider_identity_changed",
                    "error": localefmt.chu("Tài khoản này là page khác. Muốn nối page mới thì thêm một tài khoản mới.",
                                           "This account is another page. To connect a new page, add a new account.")}
    return {"ok": True, "token": dump_credentials(cr)}


# ---- HTTP -------------------------------------------------------------------------------
class PancakeError(Exception):
    """`unsure`: the request left and Pancake never gave a clear answer (a timeout, a 5xx), so what it asked for may have
    happened. `again`: a passing trouble, worth another try."""

    def __init__(self, message: str, status: int = 0, auth: bool = False, unsure: bool = False, again: bool = False):
        super().__init__(message)
        self.status = status
        self.auth = auth
        self.unsure = unsure
        self.again = again or unsure


# The connection never opened: nothing reached Pancake.
NEVER_LEFT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout, httpx.UnsupportedProtocol)


def _redact(text, token: str = "") -> str:
    t = str(text or "")
    if token:
        t = t.replace(token, "***")
    return re.sub(r"page_access_token=[^&\s\"']+", "page_access_token=***", t)


async def call_api(client, cr: dict, method: str, version: str, path: str, params=None, body=None,
                   files=None, data=None) -> dict:
    """One call to the page API. Raises PancakeError (token cut out) on a refusal, `success: false` included."""
    url = f"{_api_root()}/{version}/pages/{quote(cr['page_id'], safe='')}{path}"
    q = {k: v for k, v in (params or {}).items() if v not in (None, "")}
    q["page_access_token"] = cr["page_access_token"]
    try:
        r = await client.request(method, url, params=q, json=body, files=files, data=data,
                                 headers={"Accept": "application/json"}, follow_redirects=False)
    except httpx.HTTPError as e:
        raise PancakeError(_redact(localefmt.chu(f"Không gọi được Pancake: {type(e).__name__}",
                                                 f"Could not reach Pancake: {type(e).__name__}"),
                                   cr["page_access_token"]),
                           unsure=not isinstance(e, NEVER_LEFT), again=True) from None
    try:
        out = r.json() if r.content else {}
    except ValueError:
        out = {}
    if r.status_code >= 400 or (isinstance(out, dict) and out.get("success") is False):
        why = ""
        if isinstance(out, dict):
            why = str(out.get("message") or out.get("error") or out.get("message_code") or "")
        auth = r.status_code in (401, 403) or bool(re.search(r"token|permission|unauthori", why, re.I))
        raise PancakeError(_redact(localefmt.chu(f"Pancake từ chối ({why or 'HTTP ' + str(r.status_code)})",
                                                 f"Pancake refused ({why or 'HTTP ' + str(r.status_code)})"),
                                   cr["page_access_token"]), r.status_code, auth,
                           unsure=r.status_code >= 500, again=r.status_code == 429)
    return out if isinstance(out, dict) else {"data": out}


async def check_page(cr: dict) -> dict:
    """Do the Page ID and token work? {"ok", "network", "name"} or {"ok": False, "error", "code"}."""
    thieu = _missing(cr)
    if thieu:
        return {"ok": False, "code": "missing_fields",
                "error": localefmt.chu("Còn thiếu: " + ", ".join(thieu), "Missing: " + ", ".join(thieu))}
    if not _PAGE_ID.match(cr["page_id"]):
        return {"ok": False, "code": "invalid_page_id",
                "error": localefmt.chu("Page ID không hợp lệ.", "The Page ID is not valid.")}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0)) as c:
            await call_api(c, cr, "GET", "v2", "/conversations", {"type": "INBOX", "fields": "id"})
    except PancakeError as e:
        return {"ok": False, "code": "invalid_credentials" if e.auth else "provider_unavailable",
                "error": str(e) + localefmt.chu(". Kiểm tra lại Page ID và Page Access Token.",
                                                ". Check the Page ID and the Page Access Token.")}
    net = network_of_page(cr["page_id"])
    return {"ok": True, "network": net, "name": f"{network_name(net)} · {cr['page_id']}"}


async def verify_token(token: str) -> dict:
    cr = split_credentials(token)
    r = await check_page(cr)
    if not r.get("ok"):
        return r
    return {"ok": True, "username": cr["page_id"], "bot_name": r["name"], "vao_duoc_nhom": cr["page_id"].startswith("pzl_"),
            "account_type": r["network"], "network": r["network"],
            "meta": {"network": r["network"], "page_id": cr["page_id"]}}


# ---- Account settings -------------------------------------------------------------------
SETTINGS = ({"key": "poll_seconds", "vi": "Hỏi Pancake mỗi (giây)", "en": "Check Pancake every (seconds)",
             "min": POLL_MIN, "max": POLL_MAX, "default": POLL_DEFAULT},)
# A choice (Javis OS draws a setting with `options` as a select). An older Javis draws it as a number box and sends
# it back empty or unchanged: `clean_settings` then keeps what was stored.
COMMENT_SETTING = {"key": "comments", "vi": "Bình luận", "en": "Comments", "default": COMMENT_MODE_DEFAULT,
                   "options": (("inbox", "Hiện trong Hộp thư, mình tự trả lời", "Show in the inbox, I answer them"),
                               ("reply", "Bot trả lời công khai dưới bình luận", "The bot answers them publicly"),
                               ("off", "Không đọc bình luận", "Do not read comments"))}


def account_settings_spec() -> list:
    out = [{"key": s["key"], "nhan": localefmt.chu(s["vi"], s["en"]), "min": s["min"], "max": s["max"],
            "default": s["default"]} for s in SETTINGS]
    c = COMMENT_SETTING
    out.append({"key": c["key"], "nhan": localefmt.chu(c["vi"], c["en"]), "default": c["default"],
                "options": [{"value": v, "nhan": localefmt.chu(vi, en)} for v, vi, en in c["options"]]})
    out.append({"key": "unnamed_page", "default": "detect",
                "nhan": localefmt.chu("Tin page không có tên nhân viên", "Page messages without a staff name"),
                "options": [{"value": "detect", "nhan": localefmt.chu("Nhận diện theo thời gian", "Detect by timing")},
                            {"value": "automatic", "nhan": localefmt.chu("Luôn coi là tự động", "Always automatic")}]})
    out.append({"key": "group_staff", "type": "text", "default": "",
                "nhan": localefmt.chu("Nhân viên trong nhóm Zalo (UID hoặc tên, cách nhau bằng dấu phẩy)",
                                       "Zalo group staff (UIDs or names, separated by commas)")})
    return out


def clean_settings(data) -> tuple:
    """Validate the account form's settings: (dict, "") or (None, reason). Never clamps quietly."""
    if isinstance(data, str):
        try:
            data = json.loads(data or "{}")
        except ValueError:
            return None, localefmt.chu("Cài đặt không đọc được.", "The settings cannot be read.")
    if not isinstance(data, dict):
        return None, localefmt.chu("Cài đặt không đọc được.", "The settings cannot be read.")
    out = {}
    for s in SETTINGS:
        if s["key"] not in data:
            continue
        try:
            v = int(str(data[s["key"]]).strip())
        except (TypeError, ValueError):
            v = None
        if v is None or not s["min"] <= v <= s["max"]:
            return None, localefmt.chu(f"\"{s['vi']}\" phải từ {s['min']} đến {s['max']}.",
                                       f"\"{s['en']}\" must be {s['min']} to {s['max']}.")
        out[s["key"]] = v
    mode = str(data.get(COMMENT_SETTING["key"]) or "").strip().lower()
    if mode in COMMENT_MODES:
        out[COMMENT_SETTING["key"]] = mode
    elif mode:
        return None, localefmt.chu("Chế độ bình luận không hợp lệ.", "The comment mode is not valid.")
    unnamed = str(data.get("unnamed_page") or "").strip()
    if unnamed in ("detect", "automatic"):
        out["unnamed_page"] = unnamed
    elif unnamed:
        return None, localefmt.chu("Cách nhận diện tin page không hợp lệ.", "Invalid page message setting.")
    if "group_staff" in data:
        raw = data["group_staff"]
        if not isinstance(raw, str) or len(raw) > 4000:
            return None, localefmt.chu("Danh sách nhân viên tối đa 4000 ký tự.",
                                       "The staff list can contain up to 4000 characters.")
        out["group_staff"] = ", ".join(x.strip() for x in raw.split(",") if x.strip())
    return out, ""


def _sender_settings(account_id: str, group=False) -> tuple:
    import channel_accounts
    meta = (channel_accounts.get_account(account_id) or {}).get("meta") or {}
    names = (meta.get("group_staff") or "") if group else ""
    return {x.strip().casefold() for x in names.split(",") if x.strip()}, meta.get("unnamed_page") == "automatic"


def _is_group(cid: str, conv: dict, data: dict) -> bool:
    return (cid.startswith("pzl_g_")
            or any(isinstance(f, dict) and f.get("is_group") is True
                   for f in (conv.get("from"), data.get("conv_from")))
            or any(isinstance(c, dict) and c.get("is_group_customer") is True
                   for src in (conv, data) for c in src.get("customers") or []))


def comment_mode(account_id: str) -> str:
    """off | inbox | reply: the account's comment mode, from its meta. Unknown or missing -> the default."""
    try:
        import channel_accounts
        m = str(((channel_accounts.get_account(str(account_id or "")) or {}).get("meta") or {}).get("comments") or "")
    except Exception:  # noqa: BLE001 - a settings read never stops the poller
        m = ""
    return m if m in COMMENT_MODES else COMMENT_MODE_DEFAULT


def is_comment_chat(chat) -> bool:
    return str(chat or "").startswith(COMMENT_CHAT_PREFIX)


def raw_conversation_id(chat) -> str:
    """The Pancake conversation id of a Javis chat id: a comment thread's prefix removed."""
    c = str(chat or "")
    return c[len(COMMENT_CHAT_PREFIX):] if is_comment_chat(c) else c


def comment_note(chat_id: str = "", post: str = "") -> str:
    """What the model is told in a comment thread: the bot's answer and the owner's "Reply for me" alike. English, one
    version for every language (Javis OS answers in the customer's language)."""
    about = f' The post says: "{post}".' if post else ""
    return ("[This is a PUBLIC comment under the shop's post on a marketplace or social network, not a private chat. "
            "Your answer is posted publicly under the comment, where anyone can read it." + about + " Keep it short "
            "(one to three sentences), friendly, without markdown. Never write the customer's phone number, address or "
            "order details here. Marketplaces such as Shopee, Lazada and TikTok Shop penalise shops that move buyers "
            "off the platform: never ask for a phone number, never invite them to Zalo or another app, never post an "
            "outside link. If they need private help, ask them to message the shop.]")


def post_card(post: dict) -> dict:
    """The card the inbox shows at the top of a comment thread, from a Pancake post: {id, text, image}. {} when empty.
    Only https images; Pancake gives no link to the post on its network, so the card has none."""
    p = post if isinstance(post, dict) else {}
    text = re.sub(r"\s+", " ", str(p.get("message") or "")).strip()
    image = ""
    att = p.get("attachments") if isinstance(p.get("attachments"), dict) else {}
    for a in (att.get("data") or []):
        if not isinstance(a, dict):
            continue
        target = a.get("target") if isinstance(a.get("target"), dict) else {}
        for u in (target.get("thumbnail"), a.get("url"), target.get("url") if a.get("type") == "photo" else ""):
            if str(u or "").startswith("https://"):
                image = str(u)
                break
        if not text:
            text = re.sub(r"\s+", " ", str(a.get("description") or a.get("title") or "")).strip()
        if image:
            break
    out = {"id": str(p.get("id") or ""), "text": text[:MAX_POST_TEXT], "image": image}
    return {k: v for k, v in out.items() if v} if (out["text"] or out["image"]) else {}


# ---- Webhook ------------------------------------------------------------------------------
_RUNNING: dict = {}          # page id -> the PancakeBot transports polling it (a webhook wakes them)


def webhook_secret() -> str:
    """The secret in the webhook address, made once per Javis and kept in the pack's data folder. One address for
    every page, so Pancake's "Copy webhook settings to other pages" works."""
    f = _data_dir() / "webhook-secret"
    try:
        v = f.read_text(encoding="utf-8").strip()
        if re.match(r"^[A-Za-z0-9_-]{32,}$", v):
            return v
    except OSError:
        pass
    import secrets
    v = secrets.token_urlsafe(32)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(v, encoding="utf-8")
    os.replace(tmp, f)
    try:
        os.chmod(f, 0o600)
    except OSError:
        pass
    return v


async def webhook_info(base: str, params: dict) -> dict:
    """What the account form shows (Javis OS `GET /channels/webhook-info`): the address to paste into Pancake, and that
    it is optional."""
    url = f"{base}{WEBHOOK_PATH}?k={webhook_secret()}"
    https = base.startswith("https://")
    if https:
        warning = localefmt.chu(
            "Không bắt buộc. Dán địa chỉ này vào Cài đặt, Công cụ, Webhook của page trên Pancake (chọn sự kiện "
            "Messaging) thì tin khách tới Javis ngay, Javis cũng đỡ phải hỏi Pancake liên tục. Pancake tính thêm 1 suất "
            "kết nối mỗi page bật webhook. Không dán thì Javis vẫn tự hỏi Pancake vài giây một lần.",
            "Optional. Paste this address into the page's Settings, Tools, Webhook in Pancake (event: Messaging) and "
            "customer messages reach Javis at once, with far fewer checks. Pancake counts one more connection slot for "
            "each page with a webhook. Without it Javis still checks Pancake every few seconds.")
    else:
        warning = localefmt.chu(
            "Webhook cần Javis mở được từ Internet qua HTTPS (tên miền riêng hoặc Cloudflare Tunnel). Máy chưa có thì "
            "bỏ qua phần này: Javis vẫn tự hỏi Pancake vài giây một lần, khách vẫn được trả lời.",
            "A webhook needs Javis reachable from the Internet over HTTPS (your own domain or a Cloudflare Tunnel). "
            "Without one, skip this: Javis still checks Pancake every few seconds and customers are still answered.")
    return {"webhook_url": url, "https": https, "https_optional": True, "warning": warning}


def on_webhook(secret: str, body, verify_only: bool = False) -> tuple:
    """A call on the webhook address -> (HTTP status, answer). Wrong secret: 403. Otherwise 200 whatever the body says
    (Pancake suspends a webhook that fails too often), and the page's pollers are woken. The body only names WHICH page
    to look at; everything read afterwards comes from the API."""
    import hmac
    if not secret or not hmac.compare_digest(str(secret), webhook_secret()):
        return 403, {"ok": False}
    if verify_only:
        return 200, {"ok": True}
    d = body if isinstance(body, dict) else {}
    page = str(d.get("page_id") or "").strip()
    if str(d.get("event_type") or "") not in ("messaging", "conversation", "") or not _PAGE_ID.match(page):
        return 200, {"ok": True, "woken": 0}
    n = 0
    for bot in list(_RUNNING.get(page) or ()):
        try:
            bot.wake()
            n += 1
        except Exception as e:  # noqa: BLE001
            print(f"[pancake webhook] {type(e).__name__}: {e}", file=sys.stderr)
    return 200, {"ok": True, "woken": n}


# ---- Helpers ----------------------------------------------------------------------------
def _ts(value) -> float:
    """Pancake's time ("2024-12-25T11:06:07.000000", UTC without a zone) as epoch seconds; 0 when unreadable."""
    s = str(value or "").strip()
    if not s:
        return 0.0
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.timestamp()


_TAG = re.compile(r"<[^>]+>")


def message_words(m: dict) -> str:
    """The words of a message: the raw text, else the rendered one without its HTML (media-only messages render as
    an empty <div>)."""
    raw = str(m.get("original_message") or "").strip()
    if not raw:
        raw = html.unescape(_TAG.sub(" ", str(m.get("message") or "")))
    return re.sub(r"[ \t]+", " ", raw).strip()


def _same_words(text) -> str:
    """Words to compare a sent message with the one Pancake shows: spacing, HTML entities and the way Vietnamese marks
    are composed do not count."""
    return " ".join(unicodedata.normalize("NFC", html.unescape(str(text or ""))).split())


def md_to_plain(text: str) -> str:
    """Markdown -> the plain text a marketplace chat shows as written."""
    t = str(text or "")
    t = re.sub(r"```[a-zA-Z0-9_-]*\n?(.*?)```", r"\1", t, flags=re.S)
    t = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", r"\1", t)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r"\1 (\2)", t)
    t = re.sub(r"^#{1,6}\s+(.+?)\s*#*$", r"\1", t, flags=re.M)
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", t)
    t = re.sub(r"__(.+?)__", r"\1", t)
    t = re.sub(r"`([^`\n]+)`", r"\1", t)
    t = re.sub(r"^(\s*)[-*]\s+", r"\1• ", t, flags=re.M)
    return t


def _why(sent: int, total: int, e) -> str:
    """The reason one text did not go out whole, "" when it did."""
    if e is None:
        return ""
    why = str(e)
    if e.unsure:
        why = localefmt.chu(f"Chưa rõ tin đã tới khách chưa, xem trên Pancake trước khi gửi lại. {why}",
                            f"Unclear whether the customer got the message, check Pancake before sending again. {why}")
    if sent:
        why = localefmt.chu(f"Mới gửi được {sent}/{total} phần. {why}", f"Only {sent} of {total} parts went out. {why}")
    return why


def chunks(text: str, size: int = MAX_TEXT) -> list:
    text = str(text or "")
    out = []
    while len(text) > size:
        cut = text.rfind("\n", 0, size)
        if cut < size // 2:
            cut = text.rfind(" ", 0, size)
        if cut < size // 2:
            cut = size
        out.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    if text.strip() or not out:
        out.append(text)
    return out


def _data_dir() -> Path:
    import config
    d = Path(config.STATE_DIR) / "plugin-data" / PLUGIN_SLUG
    d.mkdir(parents=True, exist_ok=True)
    return d


# What Javis sent through ANY Pancake transport or the inbox, so the poller does not take it for a staff reply:
# message ids from Pancake's answers, and the texts themselves for a while (in case an id comes back different).
_SENT_IDS: dict = {}
_SENT_TEXTS: dict = {}
# Files Javis sent, per chat: (message id, when). A file has no words to match, so one whose id comes back different is
# matched by being a file in the same chat soon after; each send matches once.
_SENT_FILES: dict = {}


def _remember_sent(page_id: str, chat: str, mid: str, text: str) -> None:
    now = time.time()
    if mid:
        _SENT_IDS[(page_id, chat, mid)] = now
    if text:
        _SENT_TEXTS.setdefault((page_id, chat), []).append((text.strip(), now))
    if len(_SENT_IDS) > 5000:
        for k, t in list(_SENT_IDS.items()):
            if now - t > SENT_MEMORY_S:
                _SENT_IDS.pop(k, None)
    for key in list(_SENT_TEXTS):
        _SENT_TEXTS[key] = [(x, t) for x, t in _SENT_TEXTS[key] if now - t < SENT_MEMORY_S]
        if not _SENT_TEXTS[key]:
            _SENT_TEXTS.pop(key, None)


def _remember_sent_file(page_id: str, chat: str, mid: str) -> None:
    now = time.time()
    q = [(i, t) for i, t in _SENT_FILES.get((page_id, chat), []) if now - t < SENT_MEMORY_S]
    q.append((mid, now))
    _SENT_FILES[(page_id, chat)] = q[-20:]


def _file_sent_by_javis(page_id: str, chat: str, mid: str = "") -> bool:
    """True, and the send used up, when a file in this chat is one Javis sent: by id, else (no id given) the oldest
    send of the last SENT_MEMORY_S seconds."""
    now = time.time()
    q = [(i, t) for i, t in _SENT_FILES.get((page_id, chat), []) if now - t < SENT_MEMORY_S]
    hit = next((k for k, (i, _t) in enumerate(q) if i and i == mid), -1) if mid else (0 if q else -1)
    if hit >= 0:
        q.pop(hit)
    if q:
        _SENT_FILES[(page_id, chat)] = q
    else:
        _SENT_FILES.pop((page_id, chat), None)
    return hit >= 0


def _has_media(m: dict) -> bool:
    """The message carries a picture or a file a person sent (not a system card or template)."""
    return any(isinstance(a, dict) and str(a.get("type") or "").lower() not in ("template", "system_message")
               and str(a.get("url") or "").startswith(("https://", "http://"))
               for a in (m.get("attachments") or []))


def _was_sent_by_javis(page_id: str, chat: str, mid: str, text: str) -> bool:
    if mid and (page_id, chat, mid) in _SENT_IDS:
        return True
    now = time.time()
    text = str(text or "").strip()
    return bool(text) and any(x == text and now - t < TEXT_ECHO_S for x, t in _SENT_TEXTS.get((page_id, chat), []))


# ---- Transport --------------------------------------------------------------------------
class PancakeBot(HangLuot):
    """One page, polled. Same contract as the core transports (start/stop/status/send_text/send_file)."""

    REPORTS_DELIVERY = bot_delivery is not None      # `_note` tells the core what each send came to

    def __init__(self, token, chat_id, answer_fn, command_fn=None, callback_fn=None,
                 download_dir=None, commands=None, precheck_fn=None, event_fn=None,
                 giau_trang_thai=False, stt_fn=None, account_id="", **_ignored):
        self._cr = split_credentials(token)
        self.page_id = self._cr["page_id"]
        self.network = network_of_page(self.page_id)
        self.account_id = str(account_id or "")
        self.giau_trang_thai = bool(giau_trang_thai)
        self.chat_ids = parse_chat_ids(chat_id)
        self.commands = list(commands or [])
        self.answer_fn = answer_fn
        self.command_fn = command_fn
        self.callback_fn = None
        self.precheck_fn = precheck_fn
        self.event_fn = event_fn
        self.download_dir = download_dir
        self.stt_fn = stt_fn
        self._task = None
        self._current = {}
        self._cho = {}
        self._stop = False
        self._client = None
        self.status = "off"
        self.last_error = ""
        self._send_error = ""        # the last answer that did not go out: a good look at the page does not clear it
        self.bot_id = self.page_id
        self.bot_username = self.page_id
        self.loi_danh_tinh = ""
        self.doc_moi_tin_nhom = False
        self.last_inbound = 0.0
        self._state = None
        self._waiting_from = float("inf")    # `updated_at` of the oldest chat the last look had no time to read
        self._wake = None            # asyncio.Event, made in `_run` (a webhook sets it)
        self.webhook_at = 0.0        # when a webhook last woke this page
        self._posts = {}             # post id -> card, so each post is asked once
        self._comment_target = {}    # comment thread -> the comment the bot is answering

    # ---- State (what was already read) --------------------------------------------------
    def _state_file(self) -> Path:
        h = hashlib.sha1(self.page_id.encode("utf-8")).hexdigest()[:16]
        return _data_dir() / f"state-{h}.json"

    # Two clocks are kept apart on purpose: a chat's `updated_at` (from the chat list) only says "look again", and a
    # message's `inserted_at` only says "already read". Comparing one with the other would miss or replay messages if
    # Pancake ever wrote the two in different zones. `marks[chat] = [chat updated_at, newest message inserted_at]`.
    def _load_state(self) -> dict:
        st = {"baseline": None, "baseline_msg": None, "marks": {}, "seen": [], "comments_on": False}
        try:
            d = json.loads(self._state_file().read_text(encoding="utf-8"))
            if isinstance(d, dict) and d.get("page_id") == self.page_id:
                for k in ("baseline", "baseline_msg"):
                    st[k] = float(d[k]) if d.get(k) is not None else None
                for k, v in (d.get("marks") or {}).items():
                    if isinstance(v, list) and len(v) == 2:
                        st["marks"][str(k)] = [float(v[0]), float(v[1])]
                st["seen"] = [str(x) for x in (d.get("seen") or [])][-MAX_SEEN:]
                st["comments_on"] = bool(d.get("comments_on"))
        except (OSError, ValueError, TypeError):
            pass
        if len(st["marks"]) >= MAX_MARKS and st["baseline"] is not None:
            # Saved by a version that cut marks without moving the baselines (before 1.5.0): the chats it forgot are
            # older than the oldest ones kept.
            by_age = sorted(st["marks"].values())
            self._raise_baselines(st, by_age[0][0], max(v[1] for v in by_age[:20]), [v[1] for v in by_age])
        st["seen_set"] = set(st["seen"])
        return st

    @staticmethod
    def _raise_baselines(st: dict, chat_at: float, msg_at: float, kept: list) -> None:
        """A chat without a mark is read from the baselines, set when the page was connected. Left there, a chat whose
        mark was cut came back with days of old messages as news, and the bot answered them right after a staff member
        wrote (issue #2832). So the baselines follow what is forgotten: up to there, everything was read.

        `baseline_msg` is a floor for every chat of the page, so one message with a wrong time in the future must not
        raise it: it never goes past the middle of `kept`, the newest message times of the chats still remembered.
        Those are Pancake's own times too, so this holds whatever zone Pancake writes them in."""
        st["baseline"] = max(st["baseline"] or 0.0, chat_at)
        if kept:
            msg_at = min(msg_at, sorted(kept)[len(kept) // 2])
        st["baseline_msg"] = max(st["baseline_msg"] or 0.0, msg_at)

    def _save_state(self) -> None:
        st = self._state
        if st is None:
            return
        by_age = sorted(st["marks"].items(), key=lambda kv: kv[1][0])
        # Chats still waiting to be read (`MAX_CHATS_PER_POLL`) must stay news: nothing as new as them is forgotten.
        cut = [v for _cid, v in by_age[:-MAX_MARKS] if v[0] < self._waiting_from]
        marks = dict(by_age[len(cut):])
        if cut:
            self._raise_baselines(st, max(v[0] for v in cut), max(v[1] for v in cut), [v[1] for v in marks.values()])
        st["marks"] = marks
        st["seen"] = st["seen"][-MAX_SEEN:]
        st["seen_set"] = set(st["seen"])
        out = {"page_id": self.page_id, "baseline": st["baseline"], "baseline_msg": st["baseline_msg"],
               "marks": marks, "seen": st["seen"], "comments_on": bool(st.get("comments_on"))}
        f = self._state_file()
        tmp = f.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(out), encoding="utf-8")
            os.replace(tmp, f)
        except OSError as e:
            print(f"[pancake] state of {self.page_id} not saved: {type(e).__name__}", file=sys.stderr)

    def _seen(self, mid: str) -> bool:
        return mid in self._state["seen_set"]

    def _mark_seen(self, mid: str) -> None:
        if mid and mid not in self._state["seen_set"]:
            self._state["seen"].append(mid)
            self._state["seen_set"].add(mid)

    # ---- Polling --------------------------------------------------------------------------
    def _interval(self) -> int:
        try:
            import channel_accounts
            v = int(((channel_accounts.get_account(self.account_id) or {}).get("meta") or {}).get("poll_seconds")
                    or POLL_DEFAULT)
        except Exception:  # noqa: BLE001 - a settings read never stops the poller
            v = POLL_DEFAULT
        return max(POLL_MIN, min(POLL_MAX, v))

    async def poll_once(self, client) -> int:
        """One look at the page. Returns how many new customer messages were handed on."""
        if self._state is None:
            self._state = self._load_state()
        st = self._state
        kinds = self._kinds()
        # Comments on: one list of every kind (no `type`), sorted out here; off: private chats only, as before 1.3.0.
        params = {"order_by": "updated_at"} if "COMMENT" in kinds else {"type": "INBOX", "order_by": "updated_at"}
        data = await call_api(client, self._cr, "GET", "v2", "/conversations", params)
        convs = [c for c in (data.get("conversations") or []) if isinstance(c, dict) and c.get("id")]
        if st["baseline"] is None:
            # First look at this page: everything already there is history, so a new bot never answers last week's
            # messages. The baselines come from Pancake's own clocks (no skew with this machine): the newest chat,
            # and the newest message of that chat.
            st["baseline"] = max((_ts(c.get("updated_at")) for c in convs), default=0.0) or time.time()
            st["baseline_msg"] = 0.0
            if convs:
                newest = max(convs, key=lambda c: _ts(c.get("updated_at")))
                got = await call_api(client, self._cr, "GET", "v1",
                                     f"/conversations/{quote(str(newest['id']), safe='')}/messages")
                for m in (got.get("messages") or []):
                    if isinstance(m, dict):
                        st["baseline_msg"] = max(st["baseline_msg"], _ts(m.get("inserted_at")))
                        self._mark_seen(str(m.get("id") or ""))
            st["baseline_msg"] = st["baseline_msg"] or st["baseline"]
            for c in convs:
                st["marks"][str(c["id"])] = [_ts(c.get("updated_at")), st["baseline_msg"]]
            st["comments_on"] = "COMMENT" in kinds
            self._save_state()
            return 0
        if ("COMMENT" in kinds) != bool(st.get("comments_on")):
            st["comments_on"] = "COMMENT" in kinds
            if st["comments_on"]:
                # Comments just switched on (a new account, the pack updated to 1.3.0, or the owner turned them back
                # on): what is already there is history, as on the first look, so the bot never answers old comments.
                for c in convs:
                    if str(c.get("type") or "").upper() == "COMMENT":
                        up = _ts(c.get("updated_at"))
                        st["marks"][str(c["id"])] = [up, up]
                self._save_state()
                return 0
        todo = []
        for c in convs:
            if str(c.get("type") or "INBOX").upper() not in kinds:
                continue
            cid = str(c["id"])
            up = _ts(c.get("updated_at"))
            if up > (st["marks"].get(cid) or [st["baseline"]])[0]:
                todo.append((up, cid, c))
        todo.sort(key=lambda x: x[0])
        self._waiting_from = min((x[0] for x in todo[MAX_CHATS_PER_POLL:]), default=float("inf"))
        handed = 0
        for up, cid, c in todo[:MAX_CHATS_PER_POLL]:
            if self._stop:
                break
            if str(c.get("type") or "").upper() == "COMMENT":
                handed += await self._read_comment_chat(client, cid, c, up)
            else:
                handed += await self._read_chat(client, cid, c, up)
        if todo:
            self._save_state()
        return handed

    def _kinds(self) -> tuple:
        return ("INBOX",) if comment_mode(self.account_id) == "off" else ("INBOX", "COMMENT")

    async def _read_comment_chat(self, client, cid: str, conv: dict, conv_updated: float) -> int:
        """New comments of one comment thread (a top-level comment and the replies under it)."""
        st = self._state
        chat = COMMENT_CHAT_PREFIX + cid
        mark = (st["marks"].get(cid) or [0.0, st["baseline_msg"]])[1]
        data = await call_api(client, self._cr, "GET", "v1", f"/conversations/{quote(cid, safe='')}/messages")
        msgs = [m for m in (data.get("messages") or []) if isinstance(m, dict) and m.get("id")]
        fresh = [m for m in msgs if _ts(m.get("inserted_at")) > mark and not self._seen(str(m["id"]))
                 and not m.get("is_removed")]
        fresh.sort(key=lambda m: _ts(m.get("inserted_at")))
        newest = max([mark] + [_ts(m.get("inserted_at")) for m in msgs])
        handed = 0
        card = None
        _, auto = _sender_settings(self.account_id)
        triggers = self._trigger_times(msgs)
        for m in fresh:
            mid = str(m["id"])
            self._mark_seen(mid)
            f = m.get("from") if isinstance(m.get("from"), dict) else {}
            who = self._who(m, str(f.get("id") or ""), chat, triggers=triggers, auto=auto)
            if who == "customer":
                text = await self._message_text(client, m, chat)
                if not text:
                    continue
                if card is None:
                    card = await self._post_card(client, str(conv.get("post_id") or ""))
                handed += 1
                await self._on_comment(client, chat, text, m, card)
            elif who in ("staff", "seller", "automatic"):
                await self._on_staff(client, chat, m, str(f.get("name") or ""), who=who)
        st["marks"][cid] = [conv_updated, newest]
        return handed

    async def _post_card(self, client, post_id: str) -> dict:
        """The post a comment thread sits under, as the inbox card. Asked once per post; {} when Pancake has none."""
        if not post_id or not _PAGE_ID.match(post_id.replace("/", "")):
            return {}
        if post_id in self._posts:
            return self._posts[post_id]
        card = {}
        try:
            data = await call_api(client, self._cr, "GET", "v1", "/posts", {"post_ids": post_id})
            posts = [p for p in (data.get("posts") or []) if isinstance(p, dict)]
            card = post_card(posts[0]) if posts else {}
        except PancakeError as e:      # a missing card never loses the comment
            print(f"[pancake {self.page_id}] post {post_id}: {e}", file=sys.stderr)
        if len(self._posts) >= MAX_POSTS_CACHED:
            self._posts.clear()
        self._posts[post_id] = card
        return card

    async def _on_comment(self, client, chat: str, text: str, m: dict, card: dict):
        """A customer's comment. Comment mode "inbox": recorded for the owner, no bot turn. "reply": the bot answers
        under it. The bot's chosen-people list is for private chats; comments follow the comment mode."""
        if self._stop:
            return
        mode = comment_mode(self.account_id)
        if mode == "off":
            return
        self.last_inbound = time.time()
        f = m.get("from") if isinstance(m.get("from"), dict) else {}
        name = str(f.get("name") or "").strip()
        post = str((card or {}).get("text") or "")
        short = (post[:60] + "...") if len(post) > 60 else post
        cid = str(m.get("id") or "")
        meta = {
            "platform": CHANNEL, "chat_id": chat, "chat_type": "private",
            "chat_title": localefmt.chu("Bình luận", "Comment") + (f": {short}" if short else ""),
            "user_name": name, "username": "", "user_id": str(f.get("id") or "") or chat,
            "message_id": cid, "bot_username": self.bot_username, "mentioned": False, "reply_to_bot": False,
            "network": self.network, "comment": True, "comment_id": cid,
            "post_id": str((card or {}).get("id") or ""),
            # For the model only, never the inbox (Javis OS puts `ghi_chu_dau` in front of the turn's text).
            "ghi_chu_dau": comment_note(chat, post),
        }
        if card:
            # Kept on the conversation: the inbox draws it as the card at the top of the thread.
            meta["conversation_metadata"] = {"post": card}
        if mode == "inbox":
            meta["log_only"] = True
            await self.answer_fn(text, meta, None)
            return
        self._comment_target[chat] = cid
        await self._dispatch(client, chat, text, meta)

    async def _read_chat(self, client, cid: str, conv: dict, conv_updated: float) -> int:
        st = self._state
        mark = (st["marks"].get(cid) or [0.0, st["baseline_msg"]])[1]
        data = await call_api(client, self._cr, "GET", "v1", f"/conversations/{quote(cid, safe='')}/messages")
        msgs = [m for m in (data.get("messages") or []) if isinstance(m, dict) and m.get("id")]
        cust = data.get("conv_from") if isinstance(data.get("conv_from"), dict) else (conv.get("from") or {})
        cust_id = str((cust or {}).get("id") or "")
        cust_name = str((cust or {}).get("name") or "").strip()
        # A message can reach Pancake seconds after a newer one yet keep its own, older time (a reply the shop typed in
        # the marketplace's seller app syncs in late, issue #2448), so the cut is LATE_SYNC_S before the mark; the seen
        # ids keep what was already read from coming back. Never below the first look's baseline: older is history.
        since = max(st["baseline_msg"] or 0.0, mark - LATE_SYNC_S)
        fresh = [m for m in msgs if _ts(m.get("inserted_at")) > since and not self._seen(str(m["id"]))]
        fresh.sort(key=lambda m: _ts(m.get("inserted_at")))
        newest = max([mark] + [_ts(m.get("inserted_at")) for m in msgs])
        handed = 0
        group = _is_group(cid, conv, data)
        staff, auto = _sender_settings(self.account_id, group and self.network == "zalo")
        triggers = self._trigger_times(msgs, group, staff)
        if group and fresh and self.event_fn:
            await self.event_fn("thay_nhom", {"chat_id": cid, "chat_title": cust_name, "account_id": self.account_id})
        for m in fresh:
            mid = str(m["id"])
            self._mark_seen(mid)
            who = self._who(m, cust_id, cid, group=group, staff=staff, triggers=triggers, auto=auto)
            if who == "customer":
                text = await self._message_text(client, m, cid)
                if text:
                    handed += 1
                    await self._on_customer(client, cid, text, m, cust_id, cust_name, conv.get("tags"), group)
            elif who in ("staff", "seller", "automatic"):
                await self._on_staff(client, cid, m, cust_name, group, who=who)
        st["marks"][cid] = [conv_updated, newest]
        return handed

    def _author(self, m, group=False, staff=None):
        f = m.get("from") if isinstance(m.get("from"), dict) else {}
        if str(m.get("id") or "").startswith("ttads_") or any(
                isinstance(a, dict) and str(a.get("type")).lower() in ("ad_click", "come_from_tiktok_ads")
                for a in m.get("attachments") or []):
            return "ad"
        admin = str(f.get("admin_name") or "").strip()
        if f.get("ai_generated") or f.get("is_automated") or admin.casefold() == "public api":
            return "automatic"
        if admin:
            return "staff"
        # In a group a uid can belong to any participant. Names only affect handoff, never privileges.
        sender = str(f.get("id") or f.get("uid") or "")
        if f.get("admin_id") or sender == self.page_id or (not group and f.get("uid")):
            return "seller"
        if group and staff:
            name = str(f.get("name") or "").strip().casefold()
            if (any(str(f.get(k) or "").strip().casefold() in staff for k in ("id", "uid"))
                    or (not name.startswith("pzl_u_") and name in staff)):
                return "staff"
        return "customer"

    def _trigger_times(self, msgs, group=False, staff=None):
        # Use the provider's clock across the full response, including ad cards seen in an earlier poll.
        return [_ts(m.get("inserted_at")) for m in msgs
                if self._author(m, group, staff) in ("ad", "customer") and not m.get("is_removed")]

    def _who(self, m: dict, cust_id: str, chat: str, *, group=False, staff=None, triggers=(), auto=False) -> str:
        mid = str(m.get("id") or "")
        if mid and (self.page_id, chat, mid) in _SENT_IDS:
            _file_sent_by_javis(self.page_id, chat, mid)
            return "javis"
        who = self._author(m, group, staff)
        if who == "ad":
            return "automatic"
        if who == "customer":
            return who  # a customer repeating the bot's words is still a customer
        words = message_words(m)
        if _was_sent_by_javis(self.page_id, chat, "", words):
            return "javis"
        if not words and _has_media(m) and _file_sent_by_javis(self.page_id, chat):
            return "javis"
        if who == "seller":
            # #2448: a real seller-app reply can lack a name too. Keep it unless the account
            # opts out, or Pancake timestamps identify a greeting (#2568, same window as Javis).
            at = _ts(m.get("inserted_at"))
            if auto or any(t and -2 <= at - t < 10 for t in triggers):
                return "automatic"
        return who

    async def _message_text(self, client, m: dict, chat: str) -> str:
        parts = []
        words = message_words(m)
        for a in (m.get("attachments") or []):
            if isinstance(a, dict):
                line = await self._attachment_text(client, a, chat)
                if line:
                    parts.append(line)
        if words:
            parts.append(words)
        return "\n".join(parts).strip()

    async def _attachment_text(self, client, a: dict, chat: str) -> str:
        kind = str(a.get("type") or "").lower()
        url = str(a.get("url") or "")
        where = network_name(self.network)
        if kind in ("template", "system_message"):
            return ""
        if kind == "sticker":
            return localefmt.chu("[Khách gửi một sticker]", "[The customer sent a sticker]")
        if not url.startswith(("https://", "http://")):
            return ""
        if kind == "video":
            return localefmt.chu(f"[Khách gửi một video qua {where}: {url}]",
                                 f"[The customer sent a video on {where}: {url}]")
        try:
            path = await self._download(client, url, chat)
        except Exception as e:  # noqa: BLE001 - one broken file never loses the message
            return f"[{kind or 'file'}: {type(e).__name__}]"
        if kind in ("photo", "image"):
            return localefmt.chu(f"[Người dùng gửi ảnh qua {where}, đã tải về: {path}]",
                                 f"[The user sent an image on {where}, downloaded to: {path}]")
        return localefmt.chu(f"[Người dùng gửi file qua {where}, đã tải về: {path}]",
                             f"[The user sent a file on {where}, downloaded to: {path}]")

    async def _download(self, client, url: str, chat: str) -> Path:
        r = await client.get(url, follow_redirects=True)
        r.raise_for_status()
        data = r.content
        if len(data) > MAX_DOWNLOAD_MB * 1024 * 1024:
            raise ValueError("too large")
        mime = str(r.headers.get("content-type") or "").split(";")[0].strip().lower()
        ext = {"image/jpeg": ".jpg", "image/png": ".png", "image/gif": ".gif", "image/webp": ".webp",
               "application/pdf": ".pdf", "video/mp4": ".mp4"}.get(mime, "")
        if not ext:
            mm = re.search(r"\.([A-Za-z0-9]{2,5})(?:\?|$)", url)
            ext = "." + mm.group(1).lower() if mm else ""
        ddir = self.download_dir(chat) if callable(self.download_dir) else self.download_dir
        d = Path(ddir) if ddir else _data_dir() / "inbox"
        d.mkdir(parents=True, exist_ok=True)
        dest = d / f"pancake_{int(time.time() * 1000)}{ext}"
        dest.write_bytes(data)
        return dest

    async def _on_customer(self, client, chat: str, text: str, m: dict, cust_id: str, cust_name: str, tags=None, group=False):
        if self._stop:
            return
        self.last_inbound = time.time()
        f = m.get("from") if isinstance(m.get("from"), dict) else {}
        meta = {
            "platform": CHANNEL, "chat_id": chat, "chat_type": "group" if group else "private", "chat_title": cust_name,
            "user_name": str(f.get("name") or "") if group else cust_name, "username": "",
            "user_id": str(f.get("id") or f.get("uid") or "") if group else cust_id or chat,
            "message_id": str(m.get("id") or ""), "bot_username": self.bot_username,
            "mentioned": False, "reply_to_bot": False, "network": self.network,
            "labels": [t["text"].strip() for t in (tags if isinstance(tags, list) else [])
                       if isinstance(t, dict) and isinstance(t.get("text"), str) and t["text"].strip()],
            # Pancake's own clock, the one a staff message carries too (`_on_staff` "ts"), so an automatic reply right
            # after this message is told apart however late the poller read the two (`chatbot_runtime.staff_yielding`).
            "received_at": _ts(m.get("inserted_at")) or time.time(),
        }
        if self.chat_ids and chat not in self.chat_ids:
            return
        await self._dispatch(client, chat, text, meta)

    async def _on_staff(self, client, chat: str, m: dict, cust_name: str, group=False, who="staff"):
        """Keep the business side of a chat in the inbox. Unidentified seller replies still use the core timing check."""
        if not self.event_fn:
            return
        try:
            files, notes = await self._staff_files(client, m, chat)
            words = "\n".join(notes + ([message_words(m)] if message_words(m) else [])).strip()
            if not words and not files and str(m.get("id") or "").startswith("ttads_"):
                words = localefmt.chu("[Quảng cáo TikTok]", "[TikTok ad]")
            if not words and not files:
                return
            f = m.get("from") if isinstance(m.get("from"), dict) else {}
            await self.event_fn("automatic_sent" if who == "automatic" else "staff_sent", {
                "chat_type": "group" if group else "private", "network": self.network,
                "confirmed_staff": who == "staff",
                "sender_name": str(f.get("admin_name") or (f.get("name") if group else "") or ""),
                "sender_id": str(f.get("admin_id") or f.get("uid") or f.get("id") or ""),
                "chat_id": chat, "account_id": self.account_id, "customer_name": cust_name,
                "platform": CHANNEL, "text": words, "message_id": str(m.get("id") or ""),
                "files": files, "ts": _ts(m.get("inserted_at")) or time.time()})
        except Exception as e:  # noqa: BLE001
            print(f"[pancake staff] {type(e).__name__}: {e}", file=sys.stderr)

    async def _staff_files(self, client, m: dict, chat: str):
        """The pictures and files of a staff message, downloaded as `staff_sent` wants them ({path, kind, name}), and a
        line for what is not downloaded (a video, a sticker, a file that failed)."""
        files, notes = [], []
        for a in (m.get("attachments") or []):
            if not isinstance(a, dict):
                continue
            kind = str(a.get("type") or "").lower()
            url = str(a.get("url") or "")
            if kind in ("template", "system_message"):
                continue
            if kind in ("ad_click", "come_from_tiktok_ads"):
                notes.append(localefmt.chu("[Quảng cáo TikTok]", "[TikTok ad]"))
            if kind == "sticker":
                notes.append("[sticker]")
                continue
            if not url.startswith(("https://", "http://")):
                continue
            if kind == "video":
                notes.append(f"[video: {url}]")
                continue
            try:
                path = await self._download(client, url, chat)
            except Exception as e:  # noqa: BLE001 - one broken file never loses the message
                notes.append(f"[{kind or 'file'}: {type(e).__name__}]")
                continue
            image = kind in ("photo", "image")
            mm = re.search(r"/([^/?#]+\.[A-Za-z0-9]{2,5})(?:[?#]|$)", url)
            name = str(a.get("name") or "").strip() or (mm.group(1) if mm else "") or path.name
            files.append({"path": str(path), "kind": "image" if image else "file", "name": name[:120]})
        return files, notes

    # ---- Sending ------------------------------------------------------------------------
    async def _send_one(self, client, chat: str, text: str):
        out = await call_api(client, self._cr, "POST", "v1", f"/conversations/{quote(str(chat), safe='')}/messages",
                             body={"action": "reply_inbox", "message": text})
        _remember_sent(self.page_id, str(chat), str(out.get("id") or ""), text)
        return out

    async def _newest_comment(self, client, chat: str) -> str:
        """The newest customer comment of a comment thread: where a reply goes when nobody named a comment."""
        cid = raw_conversation_id(chat)
        data = await call_api(client, self._cr, "GET", "v1", f"/conversations/{quote(cid, safe='')}/messages")
        best, best_t = "", -1.0
        for m in (data.get("messages") or []):
            if not isinstance(m, dict) or not m.get("id") or m.get("is_removed"):
                continue
            f = m.get("from") if isinstance(m.get("from"), dict) else {}
            if self._who(m, str(f.get("id") or ""), chat) != "customer":
                continue
            t = _ts(m.get("inserted_at"))
            if t > best_t:
                best, best_t = str(m["id"]), t
        if not best:
            raise PancakeError(localefmt.chu("Không thấy bình luận nào của khách để trả lời",
                                             "No customer comment to reply to"))
        return best

    async def _comment_target_of(self, client, chat: str, comment_id: str = "") -> str:
        return (str(comment_id or "") or self._comment_target.get(chat) or await self._newest_comment(client, chat))

    async def _reply_comment(self, client, chat: str, text: str, comment_id: str = "", content_ids=None):
        """One public reply under a comment of thread `chat`."""
        target = await self._comment_target_of(client, chat, comment_id)
        body = {"action": "reply_comment", "message_id": target, "message": text}
        if content_ids:
            body["content_ids"] = list(content_ids)
        out = await call_api(client, self._cr, "POST", "v1",
                             f"/conversations/{quote(raw_conversation_id(chat), safe='')}/messages", body=body)
        _remember_sent(self.page_id, str(chat), str(out.get("id") or ""), text)
        return out

    def _read_until(self, chat: str):
        """The time (Pancake's clock) of the newest message this poller knew in the chat, None when it does not poll."""
        if self._state is None:
            return None
        return (self._state["marks"].get(raw_conversation_id(chat)) or [0.0, self._state["baseline_msg"] or 0.0])[1]

    async def _landed(self, client, chat: str, text: str, since: float) -> bool:
        """Is the message whose send broke off in the chat after all? A page message with the same words, newer than
        what was known before the send, that is not one Pancake already confirmed. Raises when the chat cannot be
        read."""
        data = await call_api(client, self._cr, "GET", "v1",
                              f"/conversations/{quote(raw_conversation_id(chat), safe='')}/messages")
        words = _same_words(text)
        for m in (data.get("messages") or []):
            if not isinstance(m, dict) or not m.get("id") or m.get("is_removed") or _ts(m.get("inserted_at")) <= since:
                continue
            mid = str(m["id"])
            if (self.page_id, str(chat), mid) in _SENT_IDS or self._author(m) == "customer":
                continue
            if _same_words(message_words(m)) == words:
                _remember_sent(self.page_id, str(chat), mid, "")
                return True
        return False

    async def _arrived(self, client, chat: str, text: str, since: float) -> bool:
        """A send broke off: look for the message in the chat, twice, because Pancake may show it a few seconds late.
        Raises when the chat cannot be read."""
        for wait in LOOK_WAITS_S:
            await asyncio.sleep(wait)
            if await self._landed(client, chat, text, since):
                return True
        return False

    async def _try_send(self, client, chat: str, text: str, send, since, tries: int = SEND_TRIES) -> None:
        """`send()` one message, again when Pancake fails for a moment (issue #2820). A refusal that sent nothing (429, no
        connection) is simply tried again. After a timeout or a 5xx the message may be there: from then on the chat is
        read before every other try and before giving up, and what cannot be checked is never sent twice. Raises the last
        PancakeError; `unsure` is set on it when a try may have gone through and nobody can say for certain."""
        maybe = False
        for attempt in range(tries):
            try:
                await send()
                return
            except PancakeError as e:
                last = attempt == tries - 1 or e.auth or not e.again
                if e.unsure:
                    maybe = True
                    # Known to the poller before it can meet the message and take it for a staff reply.
                    _remember_sent(self.page_id, chat, "", text)
                e.unsure = maybe
                if maybe and (since is None or tries == 1):
                    raise
                if not last:
                    await asyncio.sleep(SEND_WAIT_S * (2 ** attempt))
                if maybe:
                    try:
                        if await self._arrived(client, chat, text, since):
                            return
                    except PancakeError:
                        raise e from None
                if last:
                    raise

    async def _send_parts(self, client, chat, text, comment_id="", tries: int = SEND_TRIES) -> tuple:
        """`(sent, total, PancakeError or None)`: the messages of one text, in order, stopping at the first that fails."""
        body = md_to_plain(text).strip()
        if not body:
            return 0, 0, None
        chat = str(chat)
        since = self._read_until(chat)
        if is_comment_chat(chat):
            # One reply under one comment, never a row of them: a longer answer is cut.
            if len(body) > MAX_COMMENT:
                body = body[:MAX_COMMENT - 1].rstrip() + "…"
            parts = [body]
        else:
            parts = chunks(body)
        for i, part in enumerate(parts):
            async def send(words=part):
                if is_comment_chat(chat):
                    await self._reply_comment(client, chat, words, comment_id)
                else:
                    await self._send_one(client, chat, words)
            try:
                await self._try_send(client, chat, part, send, since, tries)
            except PancakeError as e:
                return i, len(parts), e
        return len(parts), len(parts), None

    def _note(self, chat, sent: int, error: str = "", unsure: bool = False, card: str = "") -> None:
        """What one send came to: for the inbox (`bot_delivery`), the bot card (`card`, else `error`) and the log.
        `sent` messages went out; `error` says why the next one did not."""
        if bot_delivery is not None:
            for _ in range(sent):
                bot_delivery.note(True)
            if error:
                bot_delivery.note(False, error, unsure=unsure)
        if error:
            self._send_error = self.last_error = card or error
            print(f"[pancake {self.page_id}] answer to {chat} not sent: {card or error}", file=sys.stderr)
        elif sent:
            self._send_error = ""

    async def _send(self, client, chat, text, reply_markup=None, tries: int = 1):
        """One try by default: Javis OS sends the answer to a "/..." line and the notice of a group that is not enabled
        from inside the look at the page, and no other chat is read until it is done. A bot's answer (`_handle_turn`)
        has a task of its own and asks for SEND_TRIES."""
        sent, total, e = await self._send_parts(client, chat, text, tries=tries)
        self._note(chat, sent, str(e or ""), bool(e and e.unsure), _why(sent, total, e))
        return e is None

    async def _send_text_with(self, client, chat, text, comment_id=""):
        sent, total, e = await self._send_parts(client, chat, text, comment_id)
        return e is None, _why(sent, total, e)

    async def send_text(self, chat, text, comment_id=""):
        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as c:
            return await self._send_text_with(c, chat, text, comment_id)

    async def send_file(self, path, caption="", chat=None):
        """Upload one file to the page, then send it into the chat. `(ok, error)`. In a comment thread the file goes in
        the reply under the comment, with the caption as its words (Pancake wants words in a comment reply)."""
        ok, err, _unsure = await self._send_file(path, caption, chat)
        return ok, err

    async def _again(self, call, repeatable: bool = False):
        """`call()`, tried again on a passing trouble. One that may have gone through is repeated only when doing it
        twice shows the customer nothing (`repeatable`, an upload): a file has no words to look for in the chat."""
        for attempt in range(SEND_TRIES):
            try:
                return await call()
            except PancakeError as e:
                if e.auth or not e.again or (e.unsure and not repeatable) or attempt == SEND_TRIES - 1:
                    raise
            await asyncio.sleep(SEND_WAIT_S * (2 ** attempt))

    async def _send_file(self, path, caption="", chat=None) -> tuple:
        """`send_file`, with a third value: True when nobody can say whether the customer has the file."""
        p = Path(str(path or ""))
        if not chat:
            return False, localefmt.chu("thiếu cuộc chat để gửi", "no chat to send to"), False
        if is_comment_chat(chat) and not str(caption or "").strip():
            return False, localefmt.chu("Trả lời bình luận bằng ảnh cần kèm một câu chữ",
                                        "A comment reply with an image needs a few words with it"), False
        if not p.is_file():
            return False, localefmt.chu(f"không thấy file {p.name}", f"file {p.name} not found"), False
        if p.stat().st_size > MAX_FILE_MB * 1024 * 1024:
            return False, localefmt.chu(f"{p.name} quá {MAX_FILE_MB} MB", f"{p.name} is over {MAX_FILE_MB} MB"), False
        image = p.suffix.lower() in (".jpg", ".jpeg", ".png", ".gif", ".webp")
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(90.0)) as c:
                if str(caption or "").strip() and not is_comment_chat(chat):
                    sent, total, e = await self._send_parts(c, chat, caption)
                    if e:
                        return False, _why(sent, total, e), e.unsure
                data = p.read_bytes()
                up = await self._again(lambda: call_api(c, self._cr, "POST", "v1", "/upload_contents",
                                                        files={"file": (p.name, data)}), repeatable=True)
                cid = str(up.get("id") or "").strip()
                if not cid:
                    return False, localefmt.chu("Pancake không trả mã nội dung", "Pancake returned no content id"), False
                if is_comment_chat(chat):
                    words = md_to_plain(caption).strip()[:MAX_COMMENT]
                    since = self._read_until(chat)
                    try:
                        await self._again(lambda: self._reply_comment(c, str(chat), words, "", [cid]))
                    except PancakeError as e:
                        if not e.unsure or since is None:
                            raise
                        # Unlike a file in a private chat, this one has words to look for. Not there: a plain failure,
                        # and the caller sends the words without the image.
                        _remember_sent(self.page_id, str(chat), "", words)
                        try:
                            if await self._arrived(c, str(chat), words, since):
                                return True, "", False
                        except PancakeError:
                            raise e from None
                        e.unsure = False
                        raise
                    return True, "", False
                body = {"action": "reply_inbox", "content_ids": [cid]}
                if not image:
                    body["filename"] = p.name
                out = await self._again(lambda: call_api(
                    c, self._cr, "POST", "v1", f"/conversations/{quote(str(chat), safe='')}/messages", body=body))
                _remember_sent(self.page_id, str(chat), str(out.get("id") or ""), "")
                _remember_sent_file(self.page_id, str(chat), str(out.get("id") or ""))
        except PancakeError as e:
            return False, _why(0, 1, e), e.unsure
        return True, "", False

    # ---- One turn ------------------------------------------------------------------------
    async def _handle_turn(self, client, chat, text, meta=None):
        files = []
        tools = []
        t0 = time.monotonic()

        async def progress(txt):
            name = ten_tool(txt)
            if name and name not in tools:
                tools.append(name)

        try:
            reply = await self.answer_fn(text, meta, progress)
        except asyncio.CancelledError:
            return
        except Exception as e:  # noqa: BLE001
            print(f"[pancake turn failed] {type(e).__name__}: {e}", file=sys.stderr)
            from telegram_bot import _im_khi_hong
            reply = (_im_khi_hong() if self.giau_trang_thai else f"⚠ {type(e).__name__}: {e}")
        silent = False
        if isinstance(reply, dict):
            files = reply.get("files") or []
            silent = bool(reply.get("im_lang"))
            reply = reply.get("text") or ""
        if silent and not str(reply or "").strip() and not files:
            return
        if not self.giau_trang_thai:
            reply = with_trace(reply, tools, time.monotonic() - t0)
        try:
            if is_comment_chat(chat) and files:
                # Under a comment the words and the first image go out as ONE reply.
                f0 = files[0]
                fpath, fcap = (f0.get("path"), f0.get("caption", "")) if isinstance(f0, dict) else (f0, "")
                ok, err, unsure = await self._send_file(fpath, str(reply or "").strip() or fcap, chat)
                self._note(chat, int(ok), err, unsure)
                if not ok and not unsure:
                    await self._send(client, chat, reply, tries=SEND_TRIES)
                return
            if str(reply or "").strip() or not files:
                await self._send(client, chat, reply, tries=SEND_TRIES)
            for f in files:
                fpath, fcap = (f.get("path"), f.get("caption", "")) if isinstance(f, dict) else (f, "")
                ok, err, unsure = await self._send_file(fpath, fcap, chat)
                self._note(chat, int(ok), err, unsure)
                if not ok and not self.giau_trang_thai:
                    await self._send(client, chat, f"⚠ {Path(str(fpath)).name}: {err}")
        finally:
            self._comment_target.pop(chat, None)

    # ---- Lifecycle ------------------------------------------------------------------------
    async def _run(self):
        thieu = _missing(self._cr)
        if thieu:
            self.status = "error"
            self.last_error = localefmt.chu("Còn thiếu: ", "Missing: ") + ", ".join(thieu)
            return
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(30.0))
        self._wake = asyncio.Event()
        failures = 0
        try:
            while not self._stop:
                try:
                    await self.poll_once(self._client)
                    self.status = "polling"
                    self.last_error = self._send_error     # reading works; an answer that did not go out still shows
                    self.loi_danh_tinh = ""
                    failures = 0
                except PancakeError as e:
                    failures += 1
                    self.last_error = str(e)
                    if e.auth:
                        # A token Pancake no longer accepts will not heal by itself: say so on the bot card.
                        self.status = "error"
                        self.loi_danh_tinh = str(e)
                except asyncio.CancelledError:
                    raise
                except Exception as e:  # noqa: BLE001 - one bad look never kills the poller
                    failures += 1
                    self.last_error = f"{type(e).__name__}: {e}"
                    print(f"[pancake {self.page_id}] {self.last_error}", file=sys.stderr)
                # Back off on repeated failures (Pancake down, rate limit), up to five minutes. A webhook wakes the
                # poller early, except while backing off.
                if failures:
                    await asyncio.sleep(min(300, self._interval() * (2 ** min(failures, 5))))
                else:
                    await self._wait(self._pace())
        finally:
            c, self._client = self._client, None
            if c:
                try:
                    await c.aclose()
                except Exception:  # noqa: BLE001
                    pass

    # ---- Webhook wake-up ---------------------------------------------------------------------
    def webhook_live(self) -> bool:
        return bool(self.webhook_at) and time.time() - self.webhook_at < WEBHOOK_LIVE_S

    def _pace(self) -> int:
        """Seconds until the next look by itself: the account's interval, or the slow fallback while webhooks come."""
        return max(self._interval(), WEBHOOK_FALLBACK_S) if self.webhook_live() else self._interval()

    def wake(self) -> None:
        """A webhook said this page has news: look now (see `on_webhook`)."""
        self.webhook_at = time.time()
        if self._wake is not None:
            self._wake.set()

    async def _wait(self, seconds: float) -> None:
        ev = self._wake
        if ev is None:
            await asyncio.sleep(seconds)
            return
        try:
            await asyncio.wait_for(ev.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            return
        # Woken: let a burst of events land, then one look reads them all.
        await asyncio.sleep(WEBHOOK_SETTLE_S)
        ev.clear()

    def start(self):
        self._stop = False
        self.status = "starting"
        _RUNNING.setdefault(self.page_id, set()).add(self)
        if not self._task or self._task.done():
            self._task = asyncio.create_task(self._run())

    def stop(self):
        self._stop = True
        self.status = "stopped"
        bots = _RUNNING.get(self.page_id)
        if bots is not None:
            bots.discard(self)
            if not bots:
                _RUNNING.pop(self.page_id, None)
        for t in list(self._current.values()):
            if t and not t.done():
                t.cancel()
        self._current.clear()
        self._cho.clear()
        if self._task:
            self._task.cancel()
            self._task = None


Transport = PancakeBot


async def gui(tk: dict, chat_id: str, text: str, chat_type: str = "private", reply_comment=None, **_extra):
    """Send one text from the inbox (the owner, or Javis's inbox_reply tool). `(ok, error)`. In a comment thread the
    text goes under the comment the owner pressed Reply on (`reply_comment`), else under the newest comment."""
    token = str(tk.get("token") or "").strip()
    if not token:
        return False, localefmt.chu("tài khoản Pancake này chưa có thông tin đăng nhập",
                                    "this Pancake account has no credentials yet")
    bot = PancakeBot(token, "", None, giau_trang_thai=True, account_id=str(tk.get("id") or ""))
    target = str((reply_comment or {}).get("id") or "") if isinstance(reply_comment, dict) else ""
    return await bot.send_text(chat_id, text, target)


async def send_file(tk: dict, chat_id: str, path: str, caption: str = "", chat_type: str = "private"):
    """Send one image or file the owner picked in the inbox. `(ok, error)`, as `gui`."""
    token = str(tk.get("token") or "").strip()
    if not token:
        return False, localefmt.chu("tài khoản Pancake này chưa có thông tin đăng nhập",
                                    "this Pancake account has no credentials yet")
    bot = PancakeBot(token, "", None, giau_trang_thai=True, account_id=str(tk.get("id") or ""))
    return await bot.send_file(path, caption, chat=chat_id)
