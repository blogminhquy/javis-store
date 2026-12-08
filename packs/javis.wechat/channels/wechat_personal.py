"""Personal WeChat inbox channel: the private chats of a WeChat account signed in by QR code (the `wechat-personal`
connection of this pack) land in the Javis inbox, and a Javis bot answers them, the way personal Zalo works.

UNOFFICIAL. The connection speaks the WeChat Web protocol, not an API WeChat offers for this. A bot answering
customers from a personal account is exactly the automation WeChat's terms forbid, and the account can be banned.
The pack's warnings say so before the QR scan; the account form repeats it.

How messages arrive: the connection's MCP server (mcp-nguon/javis-wechat in the store) numbers every live message.
This channel asks it every few seconds for what came after the last number (`wechat_get_updates`), through the same
MCP session the rest of Javis uses, so there is still one WeChat web session per account, and these looks are also
what keeps that session alive. Nothing leaves this machine except through that session. A message Javis sent carries
`by_javis`, a message the owner typed on the phone is `from_me` without it: the inbox shows it and the bot steps
aside.

Chat ids are the MCP's lasting ones (`wx_...`, derived from the contact's remark name or nickname, see the CLI's
README): WeChat Web hands out new contact ids at every sign-in, so those never reach the inbox.

Private chats with people only: groups, official accounts, File Transfer and friend requests are left alone.
WeChat shows plain text, so an answer's Markdown is flattened before sending.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import sys
import time
import uuid
from pathlib import Path

import localefmt
from bot_gateway import HangLuot, parse_chat_ids, ten_tool, with_trace
from channels import KenhSpec

CHANNEL = "wechat_personal"
CONNECTOR = "wechat-personal"
PLUGIN_SLUG = "wechat-inbox"

POLL_DEFAULT = 3            # seconds between two looks; the MCP runs on this machine, a look costs almost nothing
POLL_MIN, POLL_MAX = 2, 60
MAX_TEXT = 1800             # characters per message (the MCP refuses over 2000); a longer answer goes out as several
MAX_FILE_MB = 16
STOPPING = {"not_signed_in", "logged_out"}
# Lines WeChat itself writes into a chat ("you added X", a missed call): shown by the assistant's read tools, never
# handed to the bot as something a customer said.
IGNORED_TYPES = {"system", "call", "friend_request"}

SPEC = KenhSpec(
    id=CHANNEL, nhan="WeChat cá nhân", kind="bot", mau="#07C160",
    lay_token=("Quét QR WeChat ở trang Kết nối trước (thẻ WeChat cá nhân), rồi chọn tài khoản đó ở ô dưới. "
               "Không chính thức: nick có thể bị WeChat khoá, nên dùng nick phụ."),
    tom_tat=("Nick WeChat của chính bạn, đăng nhập bằng quét QR. Bot trả lời chat riêng dưới tên bạn. Không chính "
             "thức, nick có thể bị khoá."),
    nang_luc={"nhom": False, "gui_chu": True, "gui_file": True},
    en={
        "nhan": "WeChat personal",
        "lay_token": ("Scan the WeChat QR code on the Connections page first (the WeChat personal card), then pick "
                      "that account below. Unofficial: WeChat may ban the account, so use a spare one."),
        "tom_tat": ("Your own WeChat account, signed in by QR code. The bot answers private chats under your name. "
                    "Unofficial, the account may be banned."),
    },
    logo_svg=('<path fill="#07C160" d="M9.2 3.6c-3.9 0-7 2.6-7 5.9 0 1.9 1.05 3.55 2.7 4.65l-.7 2.1 2.5-1.25c.8.22 1.63.35 '
              '2.5.35 3.9 0 7-2.6 7-5.85s-3.1-5.9-7-5.9z"/><circle cx="6.9" cy="8.3" r="1" fill="#fff"/><circle cx="11.5" '
              'cy="8.3" r="1" fill="#fff"/><path fill="#07C160" stroke="#fff" stroke-width="1" d="M16 10.4c-3.2 0-5.8 2.15-5.8 '
              '4.85s2.6 4.85 5.8 4.85c.68 0 1.33-.1 1.94-.27l2.06 1.07-.57-1.75c1.42-.9 2.37-2.3 2.37-3.9 0-2.7-2.6-4.85-5.8-4.85z"/>'
              '<circle cx="14.1" cy="14.5" r=".85" fill="#fff"/><circle cx="17.9" cy="14.5" r=".85" fill="#fff"/>'),
)

MAX_ACCOUNTS_PER_BOT = 10
PUBLIC_META = ("wechat_name",)

TOKEN_FORM = {
    "fields": [
        {"key": "connection", "type": "select", "required": True, "initial": "external_id",
         "label": {"vi": "Tài khoản WeChat", "en": "WeChat account"},
         "hint": {"vi": "Các nick đã quét QR ở trang Kết nối. Chưa có thì vào Kết nối, thẻ WeChat cá nhân, quét QR "
                        "trước. Bot trả lời khách bằng chính nick này, dưới tên bạn, và WeChat có thể khoá nick vì "
                        "việc đó: dùng nick phụ.",
                  "en": "The accounts scanned on the Connections page. None yet? Open Connections, the WeChat "
                        "personal card, and scan the QR code first. The bot answers customers from this very account "
                        "under your name, and WeChat may ban the account for it: use a spare one."},
         "options": {"url": "/ext/" + PLUGIN_SLUG + "/connections", "list": "connections", "value": "id",
                     "label": "{label}", "auto_single": True, "open_connections": True,
                     "empty": {"vi": "Chưa có nick nào, quét QR ở trang Kết nối",
                               "en": "No account yet, scan the QR code on Connections"}}},
    ],
}


# ---- Connection --------------------------------------------------------------------------
def connection_id_of(token) -> str:
    """The connection id from the stored token: the form's JSON {"connection": id}, or the bare id."""
    s = token if isinstance(token, dict) else str(token or "").strip()
    if isinstance(s, str) and s.startswith("{"):
        try:
            s = json.loads(s)
        except ValueError:
            s = {}
    if isinstance(s, dict):
        s = s.get("connection") or ""
    s = str(s or "").strip()
    return s if re.match(r"^[A-Za-z0-9_-]{1,64}$", s) else ""


def connections() -> list:
    """Enabled WeChat personal connections, full (with env), for dialing the MCP."""
    try:
        import mcp_store
        return [c for c in mcp_store.resolved(enabled_only=True) if c.get("connector_id") == CONNECTOR]
    except Exception as e:  # noqa: BLE001
        print(f"[wechat-personal] connections: {type(e).__name__}: {e}", file=sys.stderr)
        return []


def connection(conn_id: str):
    for c in connections():
        if c.get("id") == conn_id:
            return c
    return None


def public_connections() -> list:
    """What the account form may see: id, the label the owner gave, WeChat's account number. Never env or secrets."""
    return [{"id": c["id"], "label": str(c.get("label") or "WeChat"),
             "account": str(((c.get("config") or {}).get("account_id")) or "")} for c in connections()]


class WeChatError(Exception):
    pass


_GONE = ("tài khoản WeChat này không còn ở trang Kết nối (hoặc đang tắt)",
         "this WeChat account is no longer on the Connections page (or is turned off)")


async def call(conn_id: str, tool: str, args: dict):
    """Call one tool of the connection's MCP through Javis's session pool. Raises WeChatError with the reason."""
    conn = connection(conn_id)
    if not conn:
        raise WeChatError(localefmt.chu(*_GONE))
    import mcp_client
    raw = await mcp_client.pool.call_tool(mcp_client._conn_spec(conn), tool, args or {})
    raw = str(raw or "")
    if raw.startswith("ERROR:"):
        msg = raw[6:].strip()
        if msg.startswith("Error:"):
            msg = msg[6:].strip()
        raise WeChatError(msg[:500] or "WeChat error")
    try:
        return json.loads(raw)
    except ValueError:
        return {"text": raw}


# ---- Account form ------------------------------------------------------------------------
def prepare_token(new: str, old=None) -> dict:
    cid = connection_id_of(new)
    if not cid:
        return {"ok": False, "code": "missing_fields",
                "error": localefmt.chu("Chọn một tài khoản WeChat.", "Pick a WeChat account.")}
    return {"ok": True, "token": json.dumps({"connection": cid})}


async def verify_token(token: str) -> dict:
    cid = connection_id_of(token)
    conn = connection(cid) if cid else None
    if not conn:
        return {"ok": False, "code": "invalid_credentials", "error": localefmt.chu(
            "Không thấy tài khoản WeChat này ở trang Kết nối (hoặc đang tắt). Quét QR ở trang Kết nối trước.",
            "This WeChat account is not on the Connections page (or is turned off). Scan the QR code there first.")}
    try:
        st = await asyncio.wait_for(call(cid, "wechat_status", {}), timeout=60)
    except Exception:  # noqa: BLE001 - a slow first start (npx download) must not block saving the account
        st = {}
    state = str((st or {}).get("state") or "")
    if state in STOPPING:
        return {"ok": False, "code": "invalid_credentials", "error": signed_out_text()}
    name = str((st or {}).get("name") or "")
    return {"ok": True, "username": cid, "bot_name": str(conn.get("label") or name or "WeChat"),
            "vao_duoc_nhom": False, "account_type": CHANNEL, "meta": {"wechat_name": name}}


def signed_out_text() -> str:
    """What the owner reads when WeChat has ended the web session: the way back, in their words, not the MCP's."""
    return localefmt.chu(
        "WeChat đã ngắt phiên web của nick này. Bảo Javis \"đăng nhập lại WeChat\" để lấy mã QR mới rồi quét bằng "
        "đúng nick đó; hoặc xoá kết nối ở trang Kết nối và quét lại từ đầu.",
        "WeChat ended this account's web session. Tell Javis \"sign in to WeChat again\" for a new QR code and scan "
        "it with that same account; or delete the connection on the Connections page and scan from scratch.")


SETTINGS = ({"key": "poll_seconds", "vi": "Xem tin mới mỗi (giây)", "en": "Check for new messages every (seconds)",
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


# ---- Text -----------------------------------------------------------------------------------
def to_plain(text: str) -> str:
    """Markdown -> plain text, which is all WeChat shows: marks dropped, links as "text (url)", bullets as dots."""
    t = str(text or "")
    t = re.sub(r"```[^\n]*\n?", "", t)
    t = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", r"\1", t)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r"\1 (\2)", t)
    t = re.sub(r"^#{1,6}\s+(.+?)\s*#*$", r"\1", t, flags=re.M)
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", t)
    t = re.sub(r"__(.+?)__", r"\1", t)
    t = re.sub(r"(?<![\w*])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])", r"\1", t)
    t = re.sub(r"`([^`\n]+)`", r"\1", t)
    t = re.sub(r"^(\s*)[-*]\s+", "\\1\u2022 ", t, flags=re.M)
    return t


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


def message_parts(text: str) -> list:
    """The messages one answer goes out as: the bot's own split marks first (several short messages, like personal
    Zalo), then a length cut."""
    try:
        import bot_split
        parts = bot_split.parts(text) or [str(text or "")]
    except Exception:  # noqa: BLE001
        parts = [str(text or "")]
    out = []
    for p in parts:
        body = to_plain(p).strip()
        if body:
            out.extend(chunks(body))
    return out


def _data_dir() -> Path:
    import config
    d = Path(config.STATE_DIR) / "plugin-data" / PLUGIN_SLUG
    d.mkdir(parents=True, exist_ok=True)
    return d


async def send_text(conn_id: str, chat: str, text: str) -> tuple:
    """Send one answer (maybe several messages). `(ok, error)`."""
    parts = message_parts(text)
    if not parts:
        return True, ""
    try:
        for part in parts:
            await call(conn_id, "wechat_send_message", {"chat_id": str(chat), "text": part})
    except WeChatError as e:
        return False, str(e)
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"
    return True, ""


async def send_one_file(conn_id: str, chat: str, path, caption: str = "") -> tuple:
    """Copy the file into the account's outbox (the only folder the MCP sends from), send it, remove the copy."""
    p = Path(str(path or ""))
    if not chat:
        return False, localefmt.chu("thiếu cuộc chat để gửi", "no chat to send to")
    if not p.is_file():
        return False, localefmt.chu(f"không thấy file {p.name}", f"file {p.name} not found")
    if p.stat().st_size > MAX_FILE_MB * 1024 * 1024:
        return False, localefmt.chu(f"{p.name} quá {MAX_FILE_MB} MB", f"{p.name} is over {MAX_FILE_MB} MB")
    conn = connection(conn_id)
    home = str(((conn or {}).get("env") or {}).get("HOME") or "")
    if not home:
        return False, localefmt.chu(*_GONE)
    box = Path(home) / ".javis-wechat" / "outbox"
    box.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", p.name)[-80:] or "file"
    dest = box / f"{uuid.uuid4().hex[:8]}-{safe}"
    try:
        shutil.copyfile(p, dest)
        await call(conn_id, "wechat_send_file", {"chat_id": str(chat), "path": str(dest)})
        words = to_plain(caption or "").strip()[:MAX_TEXT]
        if words:      # WeChat has no caption on a file: the words follow as their own message
            await call(conn_id, "wechat_send_message", {"chat_id": str(chat), "text": words})
    except WeChatError as e:
        return False, str(e)
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"
    finally:
        try:
            dest.unlink()
        except OSError:
            pass
    return True, ""


# ---- Transport ------------------------------------------------------------------------------
class WeChatPersonalBot(HangLuot):
    """One WeChat account, read from its MCP. Same contract as the core transports (start/stop/status/send_*)."""

    def __init__(self, token, chat_id, answer_fn, command_fn=None, callback_fn=None,
                 download_dir=None, commands=None, precheck_fn=None, event_fn=None,
                 giau_trang_thai=False, stt_fn=None, account_id="", **_ignored):
        self.conn_id = connection_id_of(token)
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
        self.status = "off"
        self.last_error = ""
        self.bot_id = self.conn_id
        self.bot_username = self.conn_id
        self.loi_danh_tinh = ""
        self.doc_moi_tin_nhom = False
        self.last_inbound = 0.0
        self._seq = None

    # ---- Where reading stopped ----------------------------------------------------------------
    def _state_file(self) -> Path:
        h = hashlib.sha1(self.conn_id.encode("utf-8")).hexdigest()[:16]
        return _data_dir() / f"state-{h}.json"

    def _load_seq(self):
        try:
            d = json.loads(self._state_file().read_text(encoding="utf-8"))
            if d.get("connection") == self.conn_id and d.get("seq") is not None:
                return int(d["seq"])
        except (OSError, ValueError, TypeError):
            pass
        return None

    def _save_seq(self) -> None:
        f = self._state_file()
        tmp = f.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps({"connection": self.conn_id, "seq": self._seq}), encoding="utf-8")
            os.replace(tmp, f)
        except OSError as e:
            print(f"[wechat-personal] state not saved: {type(e).__name__}", file=sys.stderr)

    def _interval(self) -> int:
        try:
            import channel_accounts
            v = int(((channel_accounts.get_account(self.account_id) or {}).get("meta") or {}).get("poll_seconds")
                    or POLL_DEFAULT)
        except Exception:  # noqa: BLE001
            v = POLL_DEFAULT
        return max(POLL_MIN, min(POLL_MAX, v))

    # ---- Reading --------------------------------------------------------------------------------
    async def poll_once(self) -> int:
        """One look. Returns how many customer messages were handed on."""
        if self._seq is None:
            self._seq = self._load_seq()
        if self._seq is None:
            # First look at this account: everything before now is history, so a new bot never answers old chats.
            r = await call(self.conn_id, "wechat_get_updates", {})
            self._check_connection(r)
            self._seq = int(r.get("latest_seq") or 0)
            self._save_seq()
            return 0
        r = await call(self.conn_id, "wechat_get_updates", {"after_seq": self._seq, "limit": 50})
        self._check_connection(r)
        if r.get("reset"):
            # The account's local store started over (a new session folder): continue from its current number.
            self._seq = int(r.get("latest_seq") or 0)
            self._save_seq()
            return 0
        handed = 0
        for ev in r.get("events") or []:
            if self._stop:
                break
            try:
                handed += await self._on_event(ev)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 - one bad message never stops the reading
                print(f"[wechat-personal] event: {type(e).__name__}: {e}", file=sys.stderr)
            self._seq = max(self._seq, int(ev.get("seq") or 0))
        if r.get("events"):
            self._save_seq()
        return handed

    def _check_connection(self, r: dict) -> None:
        state = str((r or {}).get("connection") or "")
        if state in STOPPING:
            raise WeChatError(signed_out_text())

    async def _on_event(self, ev: dict) -> int:
        if not ev.get("is_person"):
            return 0          # people only: no group, official account, File Transfer or friend request
        if str(ev.get("type") or "") in IGNORED_TYPES:
            return 0
        if ev.get("by_javis"):
            return 0          # Javis's own reply coming back
        chat = str(ev.get("chat_id") or "")
        if not chat:
            return 0
        if ev.get("from_me"):
            await self._on_staff(chat, ev)
            return 0
        text = await self._message_text(ev, chat)
        if not text:
            return 0
        await self._on_customer(chat, text, ev)
        return 1

    async def _message_text(self, ev: dict, chat: str) -> str:
        words = str(ev.get("text") or "").strip()
        media = str(ev.get("media") or "")
        kind = str(ev.get("type") or "")
        if not media or not os.path.isfile(media):
            return words
        if kind == "voice" and self.stt_fn:
            heard = await self._transcribe(media)
            if heard:
                return heard
        dest = self._copy_in(media, chat)
        if kind == "image":
            note = localefmt.chu(f"[Người dùng gửi ảnh qua WeChat, đã tải về: {dest}]",
                                 f"[The user sent an image on WeChat, downloaded to: {dest}]")
            caption = re.sub(r"^\[image\]\s*", "", words)
            return note + ("\n" + caption if caption else "")
        if kind == "voice":
            return localefmt.chu(f"[Khách gửi tin thoại qua WeChat, đã tải về: {dest}]",
                                 f"[The customer sent a voice message on WeChat, downloaded to: {dest}]")
        return localefmt.chu(f"[Người dùng gửi file qua WeChat, đã tải về: {dest}]",
                             f"[The user sent a file on WeChat, downloaded to: {dest}]") + "\n" + words

    def _copy_in(self, media: str, chat: str) -> str:
        ddir = self.download_dir(chat) if callable(self.download_dir) else self.download_dir
        d = Path(ddir) if ddir else _data_dir() / "inbox"
        d.mkdir(parents=True, exist_ok=True)
        dest = d / ("wechat_" + str(int(time.time() * 1000)) + Path(media).suffix.lower())
        shutil.copyfile(media, dest)
        return str(dest)

    async def _transcribe(self, media: str) -> str:
        try:
            import stt
            kq = await self.stt_fn(Path(media).read_bytes(), Path(media).name)
            if (kq or {}).get("ok"):
                return stt.khoi_thoai(kq.get("text"), "WeChat")
        except Exception as e:  # noqa: BLE001 - fall back to handing over the file
            print(f"[wechat-personal] voice: {type(e).__name__}: {e}", file=sys.stderr)
        return ""

    async def _on_customer(self, chat: str, text: str, ev: dict):
        if self._stop:
            return
        if self.chat_ids and chat not in self.chat_ids:
            return
        self.last_inbound = time.time()
        name = str(ev.get("chat_name") or "").strip()
        meta = {
            "platform": CHANNEL, "chat_id": chat, "chat_type": "private", "chat_title": name,
            "user_name": name, "username": "", "user_id": chat,
            "message_id": str(ev.get("id") or ""), "bot_username": self.bot_username,
            "mentioned": False, "reply_to_bot": False, "network": "wechat",
        }
        await self._dispatch(None, chat, text, meta)

    async def _on_staff(self, chat: str, ev: dict):
        """The owner answered on the phone: the inbox shows it and the bot steps aside (core rule)."""
        if not self.event_fn:
            return
        try:
            await self.event_fn("staff_sent", {
                "chat_id": chat, "account_id": self.account_id,
                "customer_name": str(ev.get("chat_name") or ""), "platform": CHANNEL,
                "text": str(ev.get("text") or ""), "message_id": str(ev.get("id") or ""), "files": [],
                "ts": time.time()})
        except Exception as e:  # noqa: BLE001
            print(f"[wechat-personal staff] {type(e).__name__}: {e}", file=sys.stderr)

    # ---- Sending --------------------------------------------------------------------------------
    async def _send(self, client, chat, text, reply_markup=None):
        ok, err = await send_text(self.conn_id, chat, text)
        if not ok:
            self.last_error = err
        return ok

    async def send_text(self, chat, text):
        return await send_text(self.conn_id, chat, text)

    async def send_file(self, path, caption="", chat=None):
        return await send_one_file(self.conn_id, chat, path, caption)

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
            print(f"[wechat-personal turn failed] {type(e).__name__}: {e}", file=sys.stderr)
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

    # ---- Lifecycle --------------------------------------------------------------------------------
    async def _run(self):
        if not self.conn_id:
            self.status = "error"
            self.last_error = localefmt.chu("Chưa chọn tài khoản WeChat.", "No WeChat account picked.")
            return
        failures = 0
        while not self._stop:
            try:
                await self.poll_once()
                self.status = "polling"
                self.last_error = ""
                self.loi_danh_tinh = ""
                failures = 0
            except WeChatError as e:
                failures += 1
                self.last_error = str(e)
                # WeChat ended the session, or the connection is gone: it will not heal by itself, say so on the bot card.
                self.status = "error"
                self.loi_danh_tinh = str(e)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 - one bad look never kills the reader
                failures += 1
                self.last_error = f"{type(e).__name__}: {e}"
                print(f"[wechat-personal {self.conn_id}] {self.last_error}", file=sys.stderr)
            await asyncio.sleep(min(300, self._interval() * (2 ** min(failures, 6))) if failures
                                else self._interval())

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


Transport = WeChatPersonalBot


async def gui(tk: dict, chat_id: str, text: str, chat_type: str = "private"):
    """Send one text from the inbox (the owner, or Javis's inbox_reply tool). `(ok, error)`."""
    cid = connection_id_of(tk.get("token"))
    if not cid:
        return False, localefmt.chu(*_GONE)
    return await send_text(cid, chat_id, text)


async def send_file(tk: dict, chat_id: str, path: str, caption: str = "", chat_type: str = "private"):
    """Send one image or file the owner picked in the inbox. `(ok, error)`, as `gui`."""
    cid = connection_id_of(tk.get("token"))
    if not cid:
        return False, localefmt.chu(*_GONE)
    return await send_one_file(cid, chat_id, path, caption)
