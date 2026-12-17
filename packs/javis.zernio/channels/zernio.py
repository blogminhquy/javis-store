"""Zernio inbox channel: direct messages of one account connected in Zernio (TikTok, WeChat, LINE, X, Telegram...)
land in the Javis inbox, and a Javis bot answers them.

Why Zernio. Some networks Javis has no channel for (TikTok DMs, LINE, X, Bluesky, Reddit, iMessage, RCS...) are
reachable through Zernio, which holds the approved platform apps. One Zernio account is one channel account here.
Networks Javis already answers itself (Facebook and Instagram through Messenger, WeChat, Telegram, WhatsApp, Slack) are
offered too, but the account form warns first: the same customer would otherwise be answered twice.

How messages arrive: Javis ASKS Zernio every few seconds through its change feed (`GET /v1/inbox/conversations` with
`updatedSince`, Zernio's documented incremental sync), then reads the newest messages of each chat that changed. No
webhook and no public address are needed, so it works on a home machine too.

What is sent where: only to https://zernio.com/api/v1, with the owner's Zernio API key in the Authorization header. The
key never goes into a log or an error message.

Where the key comes from (1.2.0): the Zernio connection already on the Connections page, picked on the form, or a key
pasted on the form. A picked connection is stored by its id only and its key is read when used, so a key changed on the
Connections page carries over and a removed connection stops the channel with a clear message. A pasted key is stored
encrypted with the account, as before.

API used (Zernio OpenAPI, https://zernio.com/openapi.json):
  GET  /v1/accounts                                                  the form's account list, and the key check
  GET  /v1/inbox/conversations?accountId=&updatedSince=&cursor=      chats written since the last look
  GET  /v1/inbox/conversations/{id}/messages?accountId=&sortOrder=desc&limit=20
  POST /v1/inbox/conversations/{id}/messages {accountId, message}    (multipart with `attachment` for a file)

Limits worth knowing (Zernio docs): 60 requests a minute on a free workspace, shared by all its keys; sending needs
billing set up on the workspace (reads work without); 10,000 sent messages a month are free. TikTok lets a business
answer only people who wrote first, at most 10 messages within 48 hours of their last one.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import httpx

import localefmt
from bot_gateway import HangLuot, parse_chat_ids, ten_tool, with_trace
from channels import KenhSpec

CHANNEL = "zernio"
PLUGIN_SLUG = "zernio-inbox"      # the pack's plugin: the account list of the form
CONNECTOR = "zernio"              # the pack's Connections-page connector (connectors/zernio.json): its key is reused
KEY_TTL = 10                      # seconds a connection's key is kept in memory between two reads

# Zernio platform -> the network name Javis uses for logos and filters. Only platforms with direct messages in
# Zernio's inbox are offered on the form.
PLATFORM_NETWORK = {
    "tiktok": "tiktok", "wechat": "wechat", "line": "line", "twitter": "x", "instagram": "instagram",
    "facebook": "facebook", "telegram": "telegram", "whatsapp": "whatsapp", "slack": "slack", "bluesky": "bluesky",
    "reddit": "reddit", "imessage": "imessage", "sms": "sms", "rcs": "rcs", "discord": "discord",
}
NETWORK_NAMES = {
    "tiktok": "TikTok", "wechat": "WeChat", "line": "LINE", "x": "X", "instagram": "Instagram",
    "facebook": "Facebook", "telegram": "Telegram", "whatsapp": "WhatsApp", "slack": "Slack", "bluesky": "Bluesky",
    "reddit": "Reddit", "imessage": "iMessage", "sms": "SMS", "rcs": "RCS", "discord": "Discord",
}
# Characters per message. TikTok counts every message against its 10-per-48-hours window, so an answer is one message
# whenever it fits; a platform that caps lower than this splits more.
MAX_TEXT = {"tiktok": 1000, "x": 9000, "line": 4500, "wechat": 600, "sms": 1500}
MAX_TEXT_DEFAULT = 2000

POLL_DEFAULT = 15           # seconds between two looks; a free Zernio workspace has 60 requests a minute in all
POLL_MIN, POLL_MAX = 10, 120
MAX_CHATS_PER_POLL = 15
MAX_SEEN = 3000
MAX_MARKS = 600
MAX_FILE_MB = 25
MAX_DOWNLOAD_MB = 20
SENT_MEMORY_S = 900

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:\-]{0,99}$")
_CONN_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

SPEC = KenhSpec(
    id=CHANNEL, nhan="Zernio", kind="bot", mau="#EF3B1C",
    lay_token=("Chọn kết nối Zernio đã có ở trang Kết nối, hoặc dán API key tạo ở zernio.com (Settings, API Keys). "
               "Rồi chọn tài khoản TikTok, WeChat, LINE... cần nối."),
    tom_tat=("Tin nhắn TikTok, WeChat, LINE, X... qua Zernio, cho những mạng Javis chưa có kênh riêng. Mỗi tài khoản "
             "Zernio một tài khoản, chỉ chat riêng."),
    nang_luc={"nhom": False, "gui_chu": True, "gui_file": True},
    en={
        "lay_token": ("Pick the Zernio connection already on the Connections page, or paste an API key made on "
                      "zernio.com (Settings, API Keys). Then pick the TikTok, WeChat, LINE... account to connect."),
        "tom_tat": ("TikTok, WeChat, LINE, X... messages through Zernio, for networks Javis has no channel of its own "
                    "for. One Zernio account per account, private chats only."),
    },
    logo_svg=('<rect width="24" height="24" rx="5.5" fill="#EF3B1C"/>'
              '<path d="M6.6 7.7l4.9-1.3c.5-.1 1 .1 1.3.5l2.9 3.3c.3.4.5.9.4 1.4l-.9 6.4h-3l.8-5.5-1.7-1.9-4.4 1.1z" '
              'fill="#fff"/>'),
)

MAX_ACCOUNTS_PER_BOT = 50
PUBLIC_META = ("network", "platform", "username", "connection_id")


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

TOKEN_FORM = {
    "fields": [
        {"key": "connection_id", "type": "select", "initial": "meta.connection_id",
         "label": {"vi": "Kết nối Zernio", "en": "Zernio connection"},
         "hint": {"vi": "Kết nối Zernio đã có ở trang Kết nối: kênh dùng lại khoá của nó, không phải dán lại. Đổi khoá ở "
                        "trang Kết nối là kênh đi theo. Chưa có thì bấm Mở Kết nối để nối một lần, hoặc chọn Không dùng "
                        "rồi dán API key bên dưới.",
                  "en": "A Zernio connection already on the Connections page: the channel reuses its key, nothing to "
                        "paste again. Change the key on the Connections page and the channel follows. None yet? Open "
                        "Connections to connect it once, or pick None and paste an API key below."},
         "options": {"url": "/ext/" + PLUGIN_SLUG + "/connections", "list": "connections", "value": "id",
                     "label": "{label}", "auto_single": True, "open_connections": True,
                     "empty": {"vi": "Không dùng, dán API key bên dưới", "en": "None, paste an API key below"}}},
        {"key": "api_key", "type": "password", "required_unless": "connection_id", "hidden_when": "connection_id",
         "label": {"vi": "API key của Zernio", "en": "Zernio API key"},
         "hint": {"vi": "zernio.com, Settings, API Keys, tạo khoá mới. Khoá đọc được mọi tài khoản đã nối ở Zernio; "
                        "Javis chỉ dùng tài khoản bạn chọn bên dưới. Muốn gửi tin, workspace Zernio phải bật thanh toán "
                        "(10.000 tin gửi mỗi tháng miễn phí).",
                  "en": "zernio.com, Settings, API Keys, create a key. It reads every account connected in Zernio; "
                        "Javis only uses the one you pick below. To send messages the Zernio workspace needs billing "
                        "set up (10,000 sent messages a month are free)."}},
        {"key": "account_id", "type": "select", "required": True, "initial": "external_id",
         "label": {"vi": "Tài khoản", "en": "Account"},
         "options": {"url": "/ext/" + PLUGIN_SLUG + "/accounts", "from": ["connection_id", "api_key"],
                     "list": "accounts", "value": "id", "label": "{name}", "network": "network", "auto_single": True,
                     "button": {"vi": "Tải tài khoản", "en": "Load accounts"},
                     "empty": {"vi": "Chọn tài khoản", "en": "Pick an account"}}},
    ],
}

_API_DEFAULT = "https://zernio.com/api/v1"


def _api_root() -> str:
    """https://zernio.com/api/v1, or a loopback fake API for tests: never any other host."""
    o = str(os.environ.get("JAVIS_ZERNIO_API") or "").strip().rstrip("/")
    if o and re.match(r"^http://(127\.0\.0\.1|localhost)(:\d+)?(/[A-Za-z0-9_./-]*)?$", o):
        return o
    return _API_DEFAULT


# ---- Credentials ------------------------------------------------------------------------
def split_credentials(raw) -> dict:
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
    conn = str(d.get("connection_id") or "").strip()
    return {"api_key": str(d.get("api_key") or "").strip(), "account_id": str(d.get("account_id") or "").strip(),
            "connection_id": conn if _CONN_ID.match(conn) else ""}


def dump_credentials(cr: dict) -> str:
    """A picked connection is stored by its id only (its key is read when used); a pasted key is stored itself."""
    if cr.get("connection_id"):
        return json.dumps({"account_id": cr["account_id"], "connection_id": cr["connection_id"]}, sort_keys=True)
    return json.dumps({"account_id": cr["account_id"], "api_key": cr["api_key"]}, sort_keys=True)


def network_of(platform: str) -> str:
    return PLATFORM_NETWORK.get(str(platform or "").strip().lower(), "")


def network_name(net: str) -> str:
    return NETWORK_NAMES.get(net, net.title() if net else "Zernio")


def _missing(cr: dict) -> list:
    out = []
    if not cr["api_key"] and not cr.get("connection_id"):
        out.append("API key")
    if not cr["account_id"]:
        out.append(localefmt.chu("Tài khoản", "Account"))
    return out


def prepare_token(new: str, old=None) -> dict:
    """What the form sent -> the token stored. An edit that leaves the key box empty keeps the saved key; an edit
    cannot repoint the account to another Zernio account (connect it as its own account)."""
    cr = split_credentials(new)
    before = split_credentials(old) if old is not None else {"api_key": "", "account_id": "", "connection_id": ""}
    if not cr["api_key"] and not cr["connection_id"]:
        cr["api_key"], cr["connection_id"] = before["api_key"], before["connection_id"]
    if cr["connection_id"]:
        cr["api_key"] = ""        # the connection's own key is read when used, never copied into the account
    thieu = _missing(cr)
    if thieu:
        return {"ok": False, "code": "missing_fields",
                "error": localefmt.chu("Còn thiếu: " + ", ".join(thieu), "Missing: " + ", ".join(thieu))}
    if not _ID.match(cr["account_id"]):
        return {"ok": False, "code": "invalid_account",
                "error": localefmt.chu("Mã tài khoản Zernio không hợp lệ.", "The Zernio account id is not valid.")}
    if cr["connection_id"] and not any(c["id"] == cr["connection_id"] for c in public_connections()):
        return {"ok": False, "code": "connection_not_found", "error": localefmt.chu(*_CONN_GONE)}
    if before["account_id"] and before["account_id"] != cr["account_id"]:
        return {"ok": False, "code": "provider_identity_changed",
                "error": localefmt.chu("Tài khoản này là tài khoản Zernio khác. Muốn nối tài khoản mới thì thêm một "
                                       "tài khoản mới.",
                                       "This account is another Zernio account. To connect a new one, add a new "
                                       "account.")}
    return {"ok": True, "token": dump_credentials(cr)}


# ---- Connection on the Connections page ---------------------------------------------------
_CONN_GONE = ("Kết nối Zernio đã chọn không còn ở trang Kết nối (hoặc đang tắt). Mở Kết nối để nối lại, hoặc sửa tài "
              "khoản này và dán API key.",
              "The picked Zernio connection is no longer on the Connections page (or is turned off). Open Connections "
              "to connect it again, or edit this account and paste an API key.")
_KEYS: dict = {}        # connection id -> (key, time read)


def _connections() -> list:
    """Enabled Zernio connections of the Connections page that hold an API key (public shape: no secret)."""
    try:
        import mcp_store
        return [c for c in mcp_store.list_connections() if c.get("connector_id") == CONNECTOR and c.get("enabled")
                and "api_key" in (c.get("secret_keys") or [])]
    except Exception as e:  # noqa: BLE001
        print(f"[zernio] connections: {type(e).__name__}", file=sys.stderr)
        return []


def _secret_key(conn_id: str) -> str:
    """The `api_key` field of one connection (connectors/zernio.json), decrypted. Only for calling Zernio here."""
    try:
        import mcp_store
        return str((mcp_store.connection_secrets(conn_id) or {}).get("api_key") or "").strip()
    except Exception as e:  # noqa: BLE001
        print(f"[zernio] connection key: {type(e).__name__}", file=sys.stderr)
        return ""


def public_connections() -> list:
    """What the form may see: id and the label the owner gave. Never a key."""
    return [{"id": str(c["id"]), "label": str(c.get("label") or "Zernio")} for c in _connections()]


def connection_key(conn_id: str, fresh: bool = False) -> str:
    """The key of one Zernio connection, read when used (kept KEY_TTL seconds). Raises ZernioError when it is gone."""
    conn_id = str(conn_id or "").strip()
    hit = _KEYS.get(conn_id)
    if hit and not fresh and time.time() - hit[1] < KEY_TTL:
        return hit[0]
    if any(str(c.get("id")) == conn_id for c in _connections()):
        k = _secret_key(conn_id)
        if k:
            _KEYS[conn_id] = (k, time.time())
            return k
    _KEYS.pop(conn_id, None)
    raise ZernioError(localefmt.chu(*_CONN_GONE), auth=True)


def key_for(cr: dict) -> str:
    """The key to call Zernio with: the picked connection's, else the pasted one."""
    return connection_key(cr["connection_id"]) if cr.get("connection_id") else cr["api_key"]


# ---- HTTP -------------------------------------------------------------------------------
class ZernioError(Exception):
    def __init__(self, message: str, status: int = 0, auth: bool = False, retry_after: float = 0.0):
        super().__init__(message)
        self.status = status
        self.auth = auth
        self.retry_after = retry_after


def _redact(text, key: str = "") -> str:
    t = str(text or "")
    if key:
        t = t.replace(key, "***")
    return re.sub(r"(?i)bearer\s+[A-Za-z0-9._\-]+", "Bearer ***", t)


_WHY = {
    401: ("API key sai hoặc đã bị thu hồi", "the API key is wrong or was revoked"),
    402: ("workspace Zernio chưa bật thanh toán nên chưa gửi được tin", "the Zernio workspace has no billing, so it "
                                                                      "cannot send yet"),
    403: ("Zernio không cho gửi (ngoài khung trả lời của nền tảng, hoặc hết lượt tin miễn phí)",
          "Zernio refused to send (outside the platform's reply window, or out of free messages)"),
    429: ("Zernio đang giới hạn số lần gọi, Javis sẽ thử lại sau", "Zernio is rate limiting, Javis retries later"),
}


async def call_api(client, key: str, method: str, path: str, params=None, body=None, files=None, data=None) -> dict:
    """One call to Zernio. Raises ZernioError (key cut out) on any refusal."""
    q = {k: v for k, v in (params or {}).items() if v not in (None, "")}
    try:
        r = await client.request(method, _api_root() + path, params=q, json=body, files=files, data=data,
                                 headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
                                 follow_redirects=False)
    except httpx.HTTPError as e:
        raise ZernioError(localefmt.chu(f"Không gọi được Zernio: {type(e).__name__}",
                                        f"Could not reach Zernio: {type(e).__name__}")) from None
    try:
        out = r.json() if r.content else {}
    except ValueError:
        out = {}
    if r.status_code >= 400 or (isinstance(out, dict) and out.get("success") is False):
        why = ""
        if isinstance(out, dict):
            e = out.get("error")
            why = str((e.get("message") or e.get("code")) if isinstance(e, dict) else (e or out.get("message") or ""))
        vi, en = _WHY.get(r.status_code, (why or f"HTTP {r.status_code}", why or f"HTTP {r.status_code}"))
        try:
            ra = float(r.headers.get("Retry-After") or 0)
        except ValueError:
            ra = 0.0
        raise ZernioError(_redact(localefmt.chu(f"Zernio từ chối: {vi}", f"Zernio refused: {en}"), key),
                          r.status_code, r.status_code == 401, ra)
    return out if isinstance(out, dict) else {"data": out}


async def list_accounts(key: str) -> list:
    """Accounts of the key's workspace that have direct messages, for the form: [{id, name, network, ...}]."""
    out = []
    async with httpx.AsyncClient(timeout=httpx.Timeout(20.0)) as c:
        got = await call_api(c, key, "GET", "/accounts",
                             {"platforms": ",".join(PLATFORM_NETWORK), "excludeHidden": "true"})
    for a in got.get("accounts") or []:
        if not isinstance(a, dict):
            continue
        aid = str(a.get("_id") or a.get("id") or "").strip()
        net = network_of(a.get("platform"))
        if not aid or not net or a.get("isActive") is False:
            continue
        user = str(a.get("username") or a.get("displayName") or aid).lstrip("@")
        out.append({"id": aid, "network": net, "platform": str(a.get("platform") or ""), "username": user,
                    "name": f"@{user} · {network_name(net)}" + (localefmt.chu(" (cần nối lại ở Zernio)",
                                                                             " (reconnect it in Zernio)")
                                                                if a.get("needsReconnection") else "")})
    return out


async def check_account(cr: dict) -> dict:
    thieu = _missing(cr)
    if thieu:
        return {"ok": False, "code": "missing_fields",
                "error": localefmt.chu("Còn thiếu: " + ", ".join(thieu), "Missing: " + ", ".join(thieu))}
    try:
        accounts = await list_accounts(key_for(cr))
    except ZernioError as e:
        return {"ok": False, "code": "invalid_credentials" if e.auth else "provider_unavailable", "error": str(e)}
    a = next((x for x in accounts if x["id"] == cr["account_id"]), None)
    if not a:
        return {"ok": False, "code": "account_not_found",
                "error": localefmt.chu("Không thấy tài khoản này trong Zernio (hoặc nó không có tin nhắn).",
                                       "This account is not in Zernio (or has no direct messages).")}
    return {"ok": True, **a}


async def verify_token(token: str) -> dict:
    cr = split_credentials(token)
    a = await check_account(cr)
    if not a.get("ok"):
        return a
    return {"ok": True, "username": cr["account_id"], "bot_name": a["name"], "vao_duoc_nhom": False,
            "account_type": a["network"], "network": a["network"],
            "meta": {"network": a["network"], "platform": a["platform"], "username": a["username"],
                     "connection_id": cr["connection_id"]}}


# ---- Account settings -------------------------------------------------------------------
SETTINGS = ({"key": "poll_seconds", "vi": "Hỏi Zernio mỗi (giây)", "en": "Check Zernio every (seconds)",
             "min": POLL_MIN, "max": POLL_MAX, "default": POLL_DEFAULT},)


def account_settings_spec() -> list:
    return [{"key": s["key"], "nhan": localefmt.chu(s["vi"], s["en"]), "min": s["min"], "max": s["max"],
             "default": s["default"]} for s in SETTINGS]


def clean_settings(data) -> tuple:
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
    return out, ""


# ---- Helpers ----------------------------------------------------------------------------
def _ts(value) -> float:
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


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")[:-4] + "Z"


def message_time(m: dict) -> float:
    return _ts(m.get("createdAt")) or _ts(m.get("sentAt"))


def md_to_plain(text: str) -> str:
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


def chunks(text: str, size: int) -> list:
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


_SENT_IDS: dict = {}
_SENT_TEXTS: dict = {}


def _remember_sent(account_id: str, chat: str, mid: str, text: str) -> None:
    now = time.time()
    if mid:
        _SENT_IDS[mid] = now
    if text:
        _SENT_TEXTS.setdefault((account_id, chat), []).append((text.strip(), now))
    if len(_SENT_IDS) > 5000:
        for k, t in list(_SENT_IDS.items()):
            if now - t > SENT_MEMORY_S:
                _SENT_IDS.pop(k, None)
    for key in list(_SENT_TEXTS):
        _SENT_TEXTS[key] = [(x, t) for x, t in _SENT_TEXTS[key] if now - t < SENT_MEMORY_S]
        if not _SENT_TEXTS[key]:
            _SENT_TEXTS.pop(key, None)


def _was_sent_by_javis(account_id: str, chat: str, mid: str, text: str) -> bool:
    if mid and mid in _SENT_IDS:
        return True
    now = time.time()
    text = str(text or "").strip()
    return bool(text) and any(x == text and now - t < SENT_MEMORY_S for x, t in _SENT_TEXTS.get((account_id, chat), []))


# ---- Transport --------------------------------------------------------------------------
class ZernioBot(HangLuot):
    """One Zernio account, polled through the change feed. Same contract as the core transports."""

    # 1.3.0 (issue #2515): reading the change feed takes nothing away from another reader, so a Javis that knows this
    # flag (`chatbot_runtime.start_filing`) keeps this account syncing into the inbox while its bot is switched off:
    # every DM is filed, no AI answers, staff reply by hand. An older Javis ignores it and stops as before.
    FILES_WHILE_OFF = True

    def __init__(self, token, chat_id, answer_fn, command_fn=None, callback_fn=None,
                 download_dir=None, commands=None, precheck_fn=None, event_fn=None,
                 giau_trang_thai=False, stt_fn=None, account_id="", **_ignored):
        self._cr = split_credentials(token)
        self.zernio_account = self._cr["account_id"]
        self.network = ""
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
        self.bot_id = self.zernio_account
        self.bot_username = self.zernio_account
        self.loi_danh_tinh = ""
        self.doc_moi_tin_nhom = False
        self.last_inbound = 0.0
        self._state = None
        self._ups = {}             # chat id -> the updatedAt last read (in memory: a restart reads each chat once more)

    def _key(self) -> str:
        """The key for this call: the picked connection's current key, or the pasted one."""
        return key_for(self._cr)

    # ---- State --------------------------------------------------------------------------
    def _state_file(self) -> Path:
        h = hashlib.sha1(self.zernio_account.encode("utf-8")).hexdigest()[:16]
        return _data_dir() / f"state-{h}.json"

    def _load_state(self) -> dict:
        st = {"since": "", "baseline": None, "marks": {}, "seen": [], "network": ""}
        try:
            d = json.loads(self._state_file().read_text(encoding="utf-8"))
            if isinstance(d, dict) and d.get("account") == self.zernio_account:
                st["since"] = str(d.get("since") or "")
                st["baseline"] = float(d["baseline"]) if d.get("baseline") is not None else None
                st["marks"] = {str(k): float(v) for k, v in (d.get("marks") or {}).items()}
                st["seen"] = [str(x) for x in (d.get("seen") or [])][-MAX_SEEN:]
                st["network"] = str(d.get("network") or "")
        except (OSError, ValueError, TypeError):
            pass
        st["seen_set"] = set(st["seen"])
        return st

    def _save_state(self) -> None:
        st = self._state
        if st is None:
            return
        st["marks"] = dict(sorted(st["marks"].items(), key=lambda kv: kv[1])[-MAX_MARKS:])
        st["seen"] = st["seen"][-MAX_SEEN:]
        st["seen_set"] = set(st["seen"])
        out = {"account": self.zernio_account, "since": st["since"], "baseline": st["baseline"],
               "marks": st["marks"], "seen": st["seen"], "network": st["network"]}
        f = self._state_file()
        tmp = f.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(out), encoding="utf-8")
            os.replace(tmp, f)
        except OSError as e:
            print(f"[zernio] state of {self.zernio_account} not saved: {type(e).__name__}", file=sys.stderr)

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
        except Exception:  # noqa: BLE001
            v = POLL_DEFAULT
        return max(POLL_MIN, min(POLL_MAX, v))

    def _network_from_meta(self) -> str:
        try:
            import channel_accounts
            return str(((channel_accounts.get_account(self.account_id) or {}).get("meta") or {}).get("network") or "")
        except Exception:  # noqa: BLE001
            return ""

    async def _changed_chats(self, client, since: str) -> tuple:
        """Every chat of this account written since `since`, oldest change first, and the next `since`."""
        chats, cursor, nxt = [], "", ""
        for _ in range(10):        # 10 pages of 100: a burst larger than that is read on the next look
            got = await call_api(client, self._key(), "GET", "/inbox/conversations",
                                 {"accountId": self.zernio_account, "updatedSince": since, "limit": 100,
                                  "cursor": cursor})
            chats += [c for c in (got.get("data") or []) if isinstance(c, dict) and c.get("id")]
            pg = got.get("pagination") or {}
            if pg.get("hasMore") and pg.get("nextCursor"):
                cursor = str(pg["nextCursor"])
                continue
            nxt = str((got.get("sync") or {}).get("nextUpdatedSince") or "")
            break
        return chats, nxt

    async def poll_once(self, client) -> int:
        """One look at the account. Returns how many new customer messages were handed on."""
        if self._state is None:
            self._state = self._load_state()
        st = self._state
        if not self.network:
            self.network = st["network"] or self._network_from_meta()
        if st["baseline"] is None:
            # First look: everything already there is history. Start the feed a few minutes back so the chats
            # changing right now are known, but answer nothing from before this moment.
            now = time.time()
            chats, nxt = await self._changed_chats(client, _iso(now - 300))
            st["baseline"] = now
            for c in chats:
                # Zernio's own time of the chat's last write, when later than this machine's clock: a message that
                # landed a moment before the first look is history too, whatever the skew between the two clocks.
                st["marks"][str(c["id"])] = max(now, _ts(c.get("updatedAt") or c.get("updatedTime")))
                if not st["network"]:
                    st["network"] = network_of(c.get("platform"))
            st["since"] = nxt or _iso(now - 60)
            self.network = self.network or st["network"]
            self._save_state()
            return 0
        chats, nxt = await self._changed_chats(client, st["since"] or _iso(time.time() - 120))
        handed, read, pending = 0, 0, False
        for c in chats:
            if self._stop:
                pending = True
                break
            cid, up = str(c["id"]), str(c.get("updatedAt") or c.get("updatedTime") or "")
            # The feed trails by a minute, so a chat comes back on the next looks: read it again only if it changed.
            if up and self._ups.get(cid) == up:
                continue
            if read >= MAX_CHATS_PER_POLL:
                pending = True        # the rest are read on the next look; the feed stays where it is until then
                break
            read += 1
            if not self.network:
                self.network = network_of(c.get("platform"))
                st["network"] = self.network
            handed += await self._read_chat(client, c)
            if up:
                self._ups[cid] = up
        if nxt and not pending:
            st["since"] = nxt
        if len(self._ups) > MAX_MARKS:
            for k in list(self._ups)[: len(self._ups) - MAX_MARKS]:
                self._ups.pop(k, None)
        self._save_state()
        return handed

    async def _read_chat(self, client, conv: dict) -> int:
        st = self._state
        cid = str(conv["id"])
        mark = st["marks"].get(cid, st["baseline"])
        got = await call_api(client, self._key(), "GET", f"/inbox/conversations/{quote(cid, safe='')}/messages",
                             {"accountId": self.zernio_account, "sortOrder": "desc", "limit": 20})
        msgs = [m for m in (got.get("messages") or []) if isinstance(m, dict) and m.get("id")]
        fresh = [m for m in msgs if message_time(m) > mark and str(m["id"]) not in st["seen_set"]]
        fresh.sort(key=message_time)
        name = str(conv.get("participantName") or "").strip()
        handed = 0
        for m in fresh:
            mid = str(m["id"])
            self._mark_seen(mid)
            who = self._who(m, cid)
            if who == "customer":
                text = await self._message_text(client, m, cid)
                if text:
                    handed += 1
                    await self._on_customer(client, cid, text, m, conv, name)
            elif who == "staff":
                await self._on_staff(cid, m, name)
        st["marks"][cid] = max([mark] + [message_time(m) for m in msgs])
        return handed

    def _who(self, m: dict, chat: str) -> str:
        """customer | staff | javis | automatic."""
        if m.get("isDeleted") or (m.get("metadata") or {}).get("standby"):
            return "automatic"       # an unsent message, or one another app owns (Zernio: a bot must skip standby)
        if str(m.get("direction") or "").lower() == "incoming":
            return "customer"
        if _was_sent_by_javis(self.zernio_account, chat, str(m.get("id") or ""), str(m.get("message") or "")):
            return "javis"
        # Outgoing. `human` = someone typed it in the Zernio inbox; null = sent from the platform's own app (the shop's
        # phone): both are a person on the shop's side, so the bot steps aside. Broadcasts, sequences, workflows and
        # other API callers are automatic.
        via = m.get("sentVia")
        return "staff" if via in ("human", None) else "automatic"

    async def _message_text(self, client, m: dict, chat: str) -> str:
        parts = []
        for a in (m.get("attachments") or []):
            if isinstance(a, dict):
                line = await self._attachment_text(client, a, chat)
                if line:
                    parts.append(line)
        words = str(m.get("message") or "").strip()
        if words:
            parts.append(words)
        return "\n".join(parts).strip()

    async def _attachment_text(self, client, a: dict, chat: str) -> str:
        kind = str(a.get("type") or "").lower()
        url = str(a.get("url") or "")
        where = network_name(self.network)
        if kind in ("template",):
            return ""
        if kind == "sticker":
            return localefmt.chu("[Khách gửi một sticker]", "[The customer sent a sticker]")
        if not url.startswith(("https://", "http://")):
            return ""
        if kind in ("video", "share"):
            return localefmt.chu(f"[Khách gửi một {'video' if kind == 'video' else 'bài chia sẻ'} qua {where}: {url}]",
                                 f"[The customer sent a {'video' if kind == 'video' else 'share'} on {where}: {url}]")
        try:
            path = await self._download(client, url, chat)
        except Exception as e:  # noqa: BLE001
            return f"[{kind or 'file'}: {type(e).__name__}]"
        if kind == "image":
            return localefmt.chu(f"[Người dùng gửi ảnh qua {where}, đã tải về: {path}]",
                                 f"[The user sent an image on {where}, downloaded to: {path}]")
        return localefmt.chu(f"[Người dùng gửi file qua {where}, đã tải về: {path}]",
                             f"[The user sent a file on {where}, downloaded to: {path}]")

    async def _download(self, client, url: str, chat: str) -> Path:
        # Zernio's own media links (WhatsApp) need the key; platform CDN links must NOT get it.
        headers = {"Authorization": f"Bearer {self._key()}"} if url.startswith(_api_root()) else {}
        r = await client.get(url, headers=headers, follow_redirects=True)
        r.raise_for_status()
        data = r.content
        if len(data) > MAX_DOWNLOAD_MB * 1024 * 1024:
            raise ValueError("too large")
        mime = str(r.headers.get("content-type") or "").split(";")[0].strip().lower()
        ext = {"image/jpeg": ".jpg", "image/png": ".png", "image/gif": ".gif", "image/webp": ".webp",
               "application/pdf": ".pdf", "audio/mpeg": ".mp3", "audio/aac": ".aac"}.get(mime, "")
        if not ext:
            mm = re.search(r"\.([A-Za-z0-9]{2,5})(?:\?|$)", url)
            ext = "." + mm.group(1).lower() if mm else ""
        ddir = self.download_dir(chat) if callable(self.download_dir) else self.download_dir
        d = Path(ddir) if ddir else _data_dir() / "inbox"
        d.mkdir(parents=True, exist_ok=True)
        dest = d / f"zernio_{int(time.time() * 1000)}{ext}"
        dest.write_bytes(data)
        return dest

    async def _on_customer(self, client, chat: str, text: str, m: dict, conv: dict, name: str):
        if self._stop:
            return
        self.last_inbound = time.time()
        sender = str(m.get("senderId") or conv.get("participantId") or chat)
        name = str(m.get("senderName") or name or "").strip()
        meta = {
            "platform": CHANNEL, "chat_id": chat, "chat_type": "private", "chat_title": name,
            "user_name": name, "username": "", "user_id": sender,
            "message_id": str(m.get("id") or ""), "bot_username": self.bot_username,
            "mentioned": False, "reply_to_bot": False, "network": self.network,
        }
        if self.chat_ids and chat not in self.chat_ids:
            return
        await self._dispatch(client, chat, text, meta)

    async def _on_staff(self, chat: str, m: dict, name: str):
        if not self.event_fn:
            return
        try:
            await self.event_fn("staff_sent", {
                "chat_id": chat, "account_id": self.account_id, "customer_name": name, "platform": CHANNEL,
                "text": str(m.get("message") or "").strip(), "message_id": str(m.get("id") or ""), "files": [],
                "ts": message_time(m) or time.time()})
        except Exception as e:  # noqa: BLE001
            print(f"[zernio staff] {type(e).__name__}: {e}", file=sys.stderr)

    # ---- Sending ------------------------------------------------------------------------
    async def _send_text_with(self, client, chat, text):
        body = md_to_plain(text).strip()
        if not body:
            return True, ""
        size = MAX_TEXT.get(self.network or "", MAX_TEXT_DEFAULT)
        try:
            for part in chunks(body, size):
                out = await call_api(client, self._key(), "POST",
                                     f"/inbox/conversations/{quote(str(chat), safe='')}/messages",
                                     body={"accountId": self.zernio_account, "message": part})
                _remember_sent(self.zernio_account, str(chat), str((out.get("data") or {}).get("messageId") or ""),
                               part)
        except ZernioError as e:
            return False, str(e)
        return True, ""

    async def _send(self, client, chat, text, reply_markup=None):
        ok, err = await self._send_text_with(client, chat, text)
        if not ok:
            self.last_error = err
        return ok

    async def send_text(self, chat, text):
        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as c:
            return await self._send_text_with(c, chat, text)

    async def send_file(self, path, caption="", chat=None):
        p = Path(str(path or ""))
        if not chat:
            return False, localefmt.chu("thiếu cuộc chat để gửi", "no chat to send to")
        if not p.is_file():
            return False, localefmt.chu(f"không thấy file {p.name}", f"file {p.name} not found")
        if p.stat().st_size > MAX_FILE_MB * 1024 * 1024:
            return False, localefmt.chu(f"{p.name} quá {MAX_FILE_MB} MB", f"{p.name} is over {MAX_FILE_MB} MB")
        cap = md_to_plain(caption).strip()
        form = {"accountId": self.zernio_account}
        if cap:
            form["message"] = cap
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(90.0)) as c:
                out = await call_api(c, self._key(), "POST",
                                     f"/inbox/conversations/{quote(str(chat), safe='')}/messages",
                                     files={"attachment": (p.name, p.read_bytes())}, data=form)
            _remember_sent(self.zernio_account, str(chat), str((out.get("data") or {}).get("messageId") or ""), cap)
        except ZernioError as e:
            return False, str(e)
        return True, ""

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
            print(f"[zernio turn failed] {type(e).__name__}: {e}", file=sys.stderr)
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
        if str(reply or "").strip() or not files:
            await self._send(client, chat, reply)
        for f in files:
            fpath, fcap = (f.get("path"), f.get("caption", "")) if isinstance(f, dict) else (f, "")
            ok, err = await self.send_file(fpath, fcap, chat=chat)
            if not ok and not self.giau_trang_thai:
                await self._send(client, chat, f"⚠ {Path(str(fpath)).name}: {err}")

    # ---- Lifecycle ------------------------------------------------------------------------
    async def _run(self):
        thieu = _missing(self._cr)
        if thieu:
            self.status = "error"
            self.last_error = localefmt.chu("Còn thiếu: ", "Missing: ") + ", ".join(thieu)
            return
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(30.0))
        failures = 0
        try:
            while not self._stop:
                wait = 0.0
                try:
                    await self.poll_once(self._client)
                    self.status = "polling"
                    self.last_error = ""
                    self.loi_danh_tinh = ""
                    failures = 0
                except ZernioError as e:
                    failures += 1
                    self.last_error = str(e)
                    wait = e.retry_after
                    if e.auth:
                        self.status = "error"
                        self.loi_danh_tinh = str(e)
                except asyncio.CancelledError:
                    raise
                except Exception as e:  # noqa: BLE001
                    failures += 1
                    self.last_error = f"{type(e).__name__}: {e}"
                    print(f"[zernio {self.zernio_account}] {self.last_error}", file=sys.stderr)
                back = min(300, self._interval() * (2 ** min(failures, 5))) if failures else self._interval()
                await asyncio.sleep(max(back, min(wait, 300)))
        finally:
            c, self._client = self._client, None
            if c:
                try:
                    await c.aclose()
                except Exception:  # noqa: BLE001
                    pass

    def start(self):
        self._stop = False
        self.status = "starting"
        if not self._task or self._task.done():
            self._task = asyncio.create_task(self._run())

    def stop(self):
        self._stop = True
        self.status = "stopped"
        for t in list(self._current.values()):
            if t and not t.done():
                t.cancel()
        self._current.clear()
        self._cho.clear()
        if self._task:
            self._task.cancel()
            self._task = None


Transport = ZernioBot


def _bot_for(tk: dict):
    token = str(tk.get("token") or "").strip()
    if not token:
        return None
    b = ZernioBot(token, "", None, giau_trang_thai=True, account_id=str(tk.get("id") or ""))
    b.network = str((tk.get("meta") or {}).get("network") or "")
    return b


async def gui(tk: dict, chat_id: str, text: str, chat_type: str = "private"):
    """Send one text from the inbox. `(ok, error)`."""
    b = _bot_for(tk)
    if b is None:
        return False, localefmt.chu("tài khoản Zernio này chưa có thông tin đăng nhập",
                                    "this Zernio account has no credentials yet")
    return await b.send_text(chat_id, text)


async def send_file(tk: dict, chat_id: str, path: str, caption: str = "", chat_type: str = "private"):
    """Send one image or file the owner picked in the inbox. `(ok, error)`."""
    b = _bot_for(tk)
    if b is None:
        return False, localefmt.chu("tài khoản Zernio này chưa có thông tin đăng nhập",
                                    "this Zernio account has no credentials yet")
    return await b.send_file(path, caption, chat=chat_id)
