"""Personal WhatsApp inbox channel: the private chats of a WhatsApp number signed in by QR code (the `whatsapp-personal`
connection of this pack) land in the Javis inbox, and a Javis bot answers them.

UNOFFICIAL. The connection runs on the community Baileys library, not on an API WhatsApp offers. A bot answering
customers from a personal number is exactly the automation WhatsApp's terms forbid, and the number can be banned.
The pack's warnings say so before the QR scan; the account form repeats it.

How messages arrive: the connection's MCP server (mcp-nguon/javis-whatsapp in the store) numbers every live message.
This channel asks it every few seconds for what came after the last number (`whatsapp_get_updates`), through the same
MCP session the rest of Javis uses, so there is still one WhatsApp socket per account. Nothing leaves this machine
except through that session. A message Javis sent carries `by_javis` (its id is chosen before sending), a message
the owner typed on the phone is `from_me` without it: the inbox shows it and the bot steps aside.

Groups are off until the owner turns them on in the account's settings (`groups` = 1). Then a group message goes to
the bot with the group's name and the sender's name; the core decides whether to speak: the group must be allowed on
the bot card, unless the bot answers "every chat on the channel" (audience `all`), which takes in every group the
number is in; and by default only a message that calls the bot is answered. Rules of this channel on top, because in a
group the account is a real person, not a bot: no canned line is ever said there, the bot stays out of a group for a
while after the owner wrote in it (by hand, from the inbox, or through the assistant), a loop guard (past
GROUP_LOOP_GUARD answers in one group within GROUP_LOOP_WINDOW the bot pauses there, because two Javis numbers in one
group would otherwise answer each other without end), and its answer quotes the message it answers. The loop guard is
not a sending cap: nothing limits how many answers the bot sends in private chats, or across groups. Only the bot's own answers count as "the bot's message" for a reply: other
messages Javis sends are the owner's. The CLI does not download what is sent in groups and does not report tags, so a
group photo reaches the bot as "[image]" and a tag is only seen when it is written as "@<this number>".

A reply to an earlier message that carried a file this channel downloaded brings that file into the turn again, so
"how much is this?" under a photo sent yesterday reaches the bot with the photo.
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

CHANNEL = "whatsapp_personal"
CONNECTOR = "whatsapp-personal"
PLUGIN_SLUG = "whatsapp-inbox"

POLL_DEFAULT = 3            # seconds between two looks; the MCP runs on this machine, a look costs almost nothing
POLL_MIN, POLL_MAX = 2, 60
MAX_TEXT = 3500             # characters per message; a longer answer goes out as several
MAX_FILE_MB = 16
GROUP_OWNER_QUIET = 600     # seconds the bot stays out of a group after the owner wrote there by hand
# Loop guard, not a sending cap: two Javis numbers in one group, each answering the other, would talk forever. A real
# conversation stays well under this; past it the bot pauses in that group until the window has room again.
GROUP_LOOP_GUARD = 20       # bot answers in one group within GROUP_LOOP_WINDOW
GROUP_LOOP_WINDOW = 600
KEEP_IDS = 300              # ids of the bot's own answers, kept so a reply to one counts as calling the bot
KEEP_FILES = 100            # files copied in, by message, kept so a reply to that message shows the file again
STOPPING = {"not_signed_in", "logged_out", "forbidden", "replaced"}

SPEC = KenhSpec(
    id=CHANNEL, nhan="WhatsApp cá nhân", kind="bot", mau="#25D366",
    lay_token=("Quét QR WhatsApp ở trang Kết nối trước (thẻ WhatsApp cá nhân), rồi chọn tài khoản đó ở ô dưới. "
               "Không chính thức: số có thể bị WhatsApp khoá, nên dùng số phụ."),
    tom_tat=("Số WhatsApp của chính bạn, đăng nhập bằng quét QR. Bot trả lời chat riêng dưới tên bạn, và nhóm bạn cho "
             "phép nếu bật nhóm ở cài đặt tài khoản. Không chính thức, số có thể bị khoá."),
    nang_luc={"nhom": True, "gui_chu": True, "gui_file": True},
    en={
        "nhan": "WhatsApp personal",
        "lay_token": ("Scan the WhatsApp QR code on the Connections page first (the WhatsApp personal card), then pick "
                      "that account below. Unofficial: WhatsApp may ban the number, so use a spare one."),
        "tom_tat": ("Your own WhatsApp number, signed in by QR code. The bot answers private chats under your name, and "
                    "the groups you allow once groups are on in the account settings. Unofficial, the number may be "
                    "banned."),
    },
    logo_svg='<path fill="#25D366" d="M17.472 14.382c-.297-.149-1.758-.867-2.03-.967-.273-.099-.471-.148-.67.15-.197.297-.767.966-.94 1.164-.173.199-.347.223-.644.075-.297-.15-1.255-.463-2.39-1.475-.883-.788-1.48-1.761-1.653-2.059-.173-.297-.018-.458.13-.606.134-.133.298-.347.446-.52.149-.174.198-.298.298-.497.099-.198.05-.371-.025-.52-.075-.149-.669-1.612-.916-2.207-.242-.579-.487-.5-.669-.51-.173-.008-.371-.01-.57-.01-.198 0-.52.074-.792.372-.272.297-1.04 1.016-1.04 2.479 0 1.462 1.065 2.875 1.213 3.074.149.198 2.096 3.2 5.077 4.487.709.306 1.262.489 1.694.625.712.227 1.36.195 1.871.118.571-.085 1.758-.719 2.006-1.413.248-.694.248-1.289.173-1.413-.074-.124-.272-.198-.57-.347m-5.421 7.403h-.004a9.87 9.87 0 01-5.031-1.378l-.361-.214-3.741.982.998-3.648-.235-.374a9.86 9.86 0 01-1.51-5.26c.001-5.45 4.436-9.884 9.888-9.884 2.64 0 5.122 1.03 6.988 2.898a9.825 9.825 0 012.893 6.994c-.003 5.45-4.437 9.884-9.885 9.884m8.413-18.297A11.815 11.815 0 0012.05 0C5.495 0 .16 5.335.157 11.892c0 2.096.547 4.142 1.588 5.945L.057 24l6.305-1.654a11.882 11.882 0 005.683 1.448h.005c6.554 0 11.89-5.335 11.893-11.893a11.821 11.821 0 00-3.48-8.413Z"/>',
)

MAX_ACCOUNTS_PER_BOT = 10
PUBLIC_META = ("phone",)

TOKEN_FORM = {
    "fields": [
        {"key": "connection", "type": "select", "required": True, "initial": "external_id",
         "label": {"vi": "Tài khoản WhatsApp", "en": "WhatsApp account"},
         "hint": {"vi": "Các số đã quét QR ở trang Kết nối. Chưa có thì vào Kết nối, thẻ WhatsApp cá nhân, quét QR "
                        "trước. Bot trả lời khách bằng chính số này, dưới tên bạn, và WhatsApp có thể khoá số vì việc "
                        "đó: dùng số phụ.",
                  "en": "The numbers scanned on the Connections page. None yet? Open Connections, the WhatsApp "
                        "personal card, and scan the QR code first. The bot answers customers from this very number "
                        "under your name, and WhatsApp may ban the number for it: use a spare one."},
         "options": {"url": "/ext/" + PLUGIN_SLUG + "/connections", "list": "connections", "value": "id",
                     "label": "{label}", "auto_single": True, "open_connections": True,
                     "empty": {"vi": "Chưa có số nào, quét QR ở trang Kết nối",
                               "en": "No number yet, scan the QR code on Connections"}}},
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
    """Enabled WhatsApp personal connections, full (with env), for dialing the MCP."""
    try:
        import mcp_store
        return [c for c in mcp_store.resolved(enabled_only=True) if c.get("connector_id") == CONNECTOR]
    except Exception as e:  # noqa: BLE001
        print(f"[whatsapp-personal] connections: {type(e).__name__}: {e}", file=sys.stderr)
        return []


def connection(conn_id: str):
    for c in connections():
        if c.get("id") == conn_id:
            return c
    return None


def public_connections() -> list:
    """What the account form may see: id, the label the owner gave, the number. Never env or secrets."""
    return [{"id": c["id"], "label": str(c.get("label") or "WhatsApp"),
             "account": str(((c.get("config") or {}).get("account_id")) or "")} for c in connections()]


class WhatsAppError(Exception):
    pass


_GONE = ("tài khoản WhatsApp này không còn ở trang Kết nối (hoặc đang tắt)",
         "this WhatsApp account is no longer on the Connections page (or is turned off)")


async def call(conn_id: str, tool: str, args: dict):
    """Call one tool of the connection's MCP through Javis's session pool. Raises WhatsAppError with the reason."""
    conn = connection(conn_id)
    if not conn:
        raise WhatsAppError(localefmt.chu(*_GONE))
    import mcp_client
    raw = await mcp_client.pool.call_tool(mcp_client._conn_spec(conn), tool, args or {})
    raw = str(raw or "")
    if raw.startswith("ERROR:"):
        msg = raw[6:].strip()
        if msg.startswith("Error:"):
            msg = msg[6:].strip()
        raise WhatsAppError(msg[:500] or "WhatsApp error")
    try:
        return json.loads(raw)
    except ValueError:
        return {"text": raw}


# ---- Account form ------------------------------------------------------------------------
def prepare_token(new: str, old=None) -> dict:
    cid = connection_id_of(new)
    if not cid:
        return {"ok": False, "code": "missing_fields",
                "error": localefmt.chu("Chọn một tài khoản WhatsApp.", "Pick a WhatsApp account.")}
    return {"ok": True, "token": json.dumps({"connection": cid})}


async def verify_token(token: str) -> dict:
    cid = connection_id_of(token)
    conn = connection(cid) if cid else None
    if not conn:
        return {"ok": False, "code": "invalid_credentials", "error": localefmt.chu(
            "Không thấy tài khoản WhatsApp này ở trang Kết nối (hoặc đang tắt). Quét QR ở trang Kết nối trước.",
            "This WhatsApp account is not on the Connections page (or is turned off). Scan the QR code there first.")}
    phone = str(((conn.get("config") or {}).get("account_id")) or "")
    try:
        st = await asyncio.wait_for(call(cid, "whatsapp_status", {}), timeout=60)
    except Exception:  # noqa: BLE001 - a slow first start (npx download) must not block saving the account
        st = {}
    state = str((st or {}).get("state") or "")
    if state in STOPPING:
        return {"ok": False, "code": "invalid_credentials", "error": localefmt.chu(
            f"WhatsApp của tài khoản này không dùng được ({state}): {st.get('error') or ''}",
            f"This account's WhatsApp cannot be used ({state}): {st.get('error') or ''}").strip()}
    phone = str((st or {}).get("number") or phone)
    return {"ok": True, "username": cid, "bot_name": str(conn.get("label") or phone or "WhatsApp"),
            "vao_duoc_nhom": True, "account_type": CHANNEL, "meta": {"phone": phone}}


SETTINGS = ({"key": "poll_seconds", "vi": "Xem tin mới mỗi (giây)", "en": "Check for new messages every (seconds)",
             "min": POLL_MIN, "max": POLL_MAX, "default": POLL_DEFAULT},
            # Off by default: a bot speaking in groups under the owner's own number is a higher ban risk, and the
            # owner of an account set up before groups existed must not find it answering there after an update.
            {"key": "groups", "vi": "Trả lời trong nhóm (1 = có, 0 = không)", "en": "Answer in groups (1 = yes, 0 = no)",
             "min": 0, "max": 1, "default": 0})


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
def md_to_whatsapp(text: str) -> str:
    """Markdown -> WhatsApp's own marks: **bold** -> *bold*, *italic* -> _italic_, links as "text (url)"."""
    t = str(text or "")
    t = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", r"\1", t)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r"\1 (\2)", t)
    t = re.sub(r"^#{1,6}\s+(.+?)\s*#*$", "\x00\\1\x00", t, flags=re.M)
    t = re.sub(r"\*\*(.+?)\*\*", "\x00\\1\x00", t)
    t = re.sub(r"__(.+?)__", "\x00\\1\x00", t)
    t = re.sub(r"(?<![\w*])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])", r"_\1_", t)
    t = t.replace("\x00", "*")
    t = re.sub(r"^(\s*)[-*]\s+", r"\1• ", t, flags=re.M)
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
    """The messages one answer goes out as: the bot's own split marks first (several short messages),
    then a length cut."""
    try:
        import bot_split
        parts = bot_split.parts(text) or [str(text or "")]
    except Exception:  # noqa: BLE001
        parts = [str(text or "")]
    out = []
    for p in parts:
        body = md_to_whatsapp(p).strip()
        if body:
            out.extend(chunks(body))
    return out


def _data_dir() -> Path:
    import config
    d = Path(config.STATE_DIR) / "plugin-data" / PLUGIN_SLUG
    d.mkdir(parents=True, exist_ok=True)
    return d


def _sent_id(r) -> str:
    return str((r or {}).get("message_id") or "") if isinstance(r, dict) else ""


async def send_text(conn_id: str, chat: str, text: str, quote: str = "", sent_ids=None) -> tuple:
    """Send one answer (maybe several messages). `(ok, error)`. `quote`: id of the message the first part quotes; when
    WhatsApp's store no longer has it, the part goes out without the quote rather than not at all. `sent_ids`: a list
    that gets the id of every message sent."""
    ids = sent_ids if isinstance(sent_ids, list) else []
    parts = message_parts(text)
    if not parts:
        return True, ""
    try:
        for i, part in enumerate(parts):
            args = {"chat_id": str(chat), "text": part}
            if quote and i == 0:
                try:
                    ids.append(_sent_id(await call(conn_id, "whatsapp_send_message", dict(args, reply_to_id=str(quote)))))
                    continue
                except WhatsAppError as e:
                    if "reply_to_id" not in str(e):
                        raise
            ids.append(_sent_id(await call(conn_id, "whatsapp_send_message", args)))
    except WhatsAppError as e:
        return False, str(e)
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"
    return True, ""


async def send_one_file(conn_id: str, chat: str, path, caption: str = "", sent_ids=None) -> tuple:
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
    box = Path(home) / ".javis-whatsapp" / "outbox"
    box.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", p.name)[-80:] or "file"
    dest = box / f"{uuid.uuid4().hex[:8]}-{safe}"
    try:
        shutil.copyfile(p, dest)
        r = await call(conn_id, "whatsapp_send_file", {"chat_id": str(chat), "path": str(dest),
                                                        "caption": md_to_whatsapp(caption or "")[:1000]})
        if isinstance(sent_ids, list):
            sent_ids.append(_sent_id(r))
    except WhatsAppError as e:
        return False, str(e)
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"
    finally:
        try:
            dest.unlink()
        except OSError:
            pass
    return True, ""


def phone_of(jid: str) -> str:
    """The number of a phone-number chat id ("8491...@s.whatsapp.net"), else ""."""
    s = str(jid or "")
    return s.split("@")[0].split(":")[0] if s.endswith("@s.whatsapp.net") else ""


def only_a_label(ev: dict, text: str) -> bool:
    """True when a message is nothing but the CLI's label for something nobody here can see or hear ("[image]",
    "[voice message 0:12]", "[sticker]"): no words of its own and no downloaded file."""
    return (str(ev.get("type") or "text") != "text" and not ev.get("media")
            and bool(re.fullmatch(r"\[[^\]\n]*\]", str(text or "").strip())))


def quiet_in_groups(precheck_fn):
    """The core's check before a turn, minus its canned lines in groups. In a group this account is a real person:
    a stock sentence ("this group is not enabled for me yet") would tell everybody a machine answers for them. The
    decision to stay silent is kept, only the sentence is dropped."""
    if not callable(precheck_fn):
        return precheck_fn

    def check(text, meta=None):
        r = precheck_fn(text, meta)
        if isinstance(r, dict) and r.get("reply") and str((meta or {}).get("chat_type") or "") == "group":
            return {}
        return r
    return check


# ---- Transport ------------------------------------------------------------------------------
class WhatsAppPersonalBot(HangLuot):
    """One WhatsApp number, read from its MCP. Same contract as the core transports (start/stop/status/send_*)."""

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
        self.precheck_fn = quiet_in_groups(precheck_fn)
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
        self._bot_ids = []          # "<chat> <message id>" of the bot's own answers, oldest first (KEEP_IDS)
        self._files = {}            # "<chat> <message id>" -> file copied in from that message (KEEP_FILES)
        self._owner_spoke = {}      # group -> when the owner last wrote there (by hand, inbox or assistant)
        self._sending = {}          # chat -> bot sends in flight there
        self._answers = {}          # group -> times of the bot's answers there (GROUP_LOOP_WINDOW)

    # ---- Where reading stopped ----------------------------------------------------------------
    def _state_file(self) -> Path:
        h = hashlib.sha1(self.conn_id.encode("utf-8")).hexdigest()[:16]
        return _data_dir() / f"state-{h}.json"

    def _load_seq(self):
        """The saved reading number (None on a first look), with the ids and files kept beside it."""
        try:
            d = json.loads(self._state_file().read_text(encoding="utf-8"))
            if d.get("connection") == self.conn_id and d.get("seq") is not None:
                ids = d.get("bot_ids")
                files = d.get("files")
                self._bot_ids = [str(x) for x in ids][-KEEP_IDS:] if isinstance(ids, list) else []
                # A path from the file is only trusted inside the folder this channel copies that chat's files to.
                self._files = {str(k): str(v) for k, v in list(files.items())[-KEEP_FILES:]
                               if self._own_file(str(k).split(" ", 1)[0], str(v))} if isinstance(files, dict) else {}
                return int(d["seq"])
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        return None

    def _save_seq(self) -> None:
        f = self._state_file()
        tmp = f.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps({"connection": self.conn_id, "seq": self._seq,
                                       "bot_ids": self._bot_ids[-KEEP_IDS:],
                                       "files": dict(list(self._files.items())[-KEEP_FILES:])}), encoding="utf-8")
            os.replace(tmp, f)
        except OSError as e:
            print(f"[whatsapp-personal] state not saved: {type(e).__name__}", file=sys.stderr)

    def _account_meta(self) -> dict:
        try:
            import channel_accounts
            return dict((channel_accounts.get_account(self.account_id) or {}).get("meta") or {})
        except Exception:  # noqa: BLE001
            return {}

    def _interval(self) -> int:
        try:
            v = int(self._account_meta().get("poll_seconds") or POLL_DEFAULT)
        except (TypeError, ValueError):
            v = POLL_DEFAULT
        return max(POLL_MIN, min(POLL_MAX, v))

    def _groups_on(self) -> bool:
        try:
            return int(self._account_meta().get("groups") or 0) == 1
        except (TypeError, ValueError):
            return False

    def _own_number(self) -> str:
        conn = connection(self.conn_id) or {}
        return re.sub(r"\D", "", str((conn.get("config") or {}).get("account_id") or ""))

    # ---- Reading --------------------------------------------------------------------------------
    async def poll_once(self) -> int:
        """One look. Returns how many customer messages were handed on."""
        if self._seq is None:
            self._seq = self._load_seq()
        if self._seq is None:
            # First look at this number: everything before now is history, so a new bot never answers old chats.
            r = await call(self.conn_id, "whatsapp_get_updates", {})
            self._check_connection(r)
            self._seq = int(r.get("latest_seq") or 0)
            self._save_seq()
            return 0
        r = await call(self.conn_id, "whatsapp_get_updates", {"after_seq": self._seq, "limit": 50})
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
                print(f"[whatsapp-personal] event: {type(e).__name__}: {e}", file=sys.stderr)
            self._seq = max(self._seq, int(ev.get("seq") or 0))
        if r.get("events"):
            self._save_seq()
        return handed

    def _check_connection(self, r: dict) -> None:
        state = str((r or {}).get("connection") or "")
        if state in STOPPING:
            raise WhatsAppError(str(r.get("error") or state))

    async def _on_event(self, ev: dict) -> int:
        chat = str(ev.get("chat_id") or "")
        if not chat:
            return 0
        if ev.get("by_javis"):
            # Something Javis sent, coming back: never answered. The bot's own answer (its id came back from the send,
            # or a send of the bot is still in flight in this chat) is remembered, so a reply to it calls the bot.
            # Anything else Javis sent is the owner's: from the inbox, or the assistant on the owner's word.
            mid = str(ev.get("id") or "")
            if f"{chat} {mid}" in self._bot_ids:
                return 0
            if self._sending.get(chat):
                self._remember_bot_id(chat, mid)
            elif ev.get("is_group") and self._groups_on():
                self._owner_spoke[chat] = time.time()
            return 0
        if ev.get("is_group"):
            return await self._on_group(chat, ev)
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
            return self._with_quoted_file(words, ev, chat)
        if kind in ("voice", "audio") and self.stt_fn:
            heard = await self._transcribe(media)
            if heard:
                return heard
        dest = self._copy_in(media, chat)
        if kind in ("image", "file", "video"):
            self._remember_file(chat, ev, dest)
        if kind == "image":
            note = localefmt.chu(f"[Người dùng gửi ảnh qua WhatsApp, đã tải về: {dest}]",
                                 f"[The user sent an image on WhatsApp, downloaded to: {dest}]")
            caption = re.sub(r"^\[image\]\s*", "", words)
            return note + ("\n" + caption if caption else "")
        if kind in ("voice", "audio"):
            return localefmt.chu(f"[Khách gửi tin thoại qua WhatsApp, đã tải về: {dest}]",
                                 f"[The customer sent a voice message on WhatsApp, downloaded to: {dest}]")
        return localefmt.chu(f"[Người dùng gửi file qua WhatsApp, đã tải về: {dest}]",
                             f"[The user sent a file on WhatsApp, downloaded to: {dest}]") + "\n" + words

    def _remember_bot_id(self, chat: str, mid: str) -> None:
        key = f"{chat} {mid}"
        if mid and key not in self._bot_ids:
            self._bot_ids = (self._bot_ids + [key])[-KEEP_IDS:]

    def _inbox_dir(self, chat: str) -> Path:
        ddir = self.download_dir(chat) if callable(self.download_dir) else self.download_dir
        return Path(ddir) if ddir else _data_dir() / "inbox"

    def _own_file(self, chat: str, path: str) -> bool:
        """True when `path` is an existing file inside the folder this channel copies `chat`'s files to."""
        try:
            p = Path(path).resolve()
            return p.is_file() and p.is_relative_to(self._inbox_dir(chat).resolve())
        except (OSError, ValueError, TypeError):
            return False

    def _remember_file(self, chat: str, ev: dict, path: str) -> None:
        mid = str(ev.get("id") or "")
        if mid:
            key = f"{chat} {mid}"
            self._files.pop(key, None)
            self._files[key] = str(path)
            while len(self._files) > KEEP_FILES:
                self._files.pop(next(iter(self._files)))

    def _with_quoted_file(self, words: str, ev: dict, chat: str) -> str:
        """`words` plus the file of the message they reply to, when this channel downloaded it earlier and it is still
        there. Written as the usual download line, so the bot sees an image as an image."""
        path = self._files.get(f"{chat} {ev.get('reply_to') or ''}") if ev.get("reply_to") else ""
        if not path or not self._own_file(chat, path) or path in words:
            return words
        if Path(path).suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
            note = localefmt.chu(f"[Người dùng gửi ảnh này qua WhatsApp ở tin đang được trả lời, đã tải về: {path}]",
                                 f"[The user sent this image on WhatsApp in the message being replied to, "
                                 f"downloaded to: {path}]")
        else:
            note = localefmt.chu(f"[Người dùng gửi file này qua WhatsApp ở tin đang được trả lời, đã tải về: {path}]",
                                 f"[The user sent this file on WhatsApp in the message being replied to, "
                                 f"downloaded to: {path}]")
        return (words + "\n" + note).strip() if words else note

    def _copy_in(self, media: str, chat: str) -> str:
        d = self._inbox_dir(chat)
        d.mkdir(parents=True, exist_ok=True)
        # The folder is shared by every chat and one look copies several files in the same millisecond: the random
        # part keeps one customer's file from being written over by another's.
        dest = d / ("whatsapp_" + str(int(time.time() * 1000)) + "_" + uuid.uuid4().hex + Path(media).suffix.lower())
        shutil.copyfile(media, dest)
        return str(dest)

    async def _transcribe(self, media: str) -> str:
        try:
            import stt
            kq = await self.stt_fn(Path(media).read_bytes(), Path(media).name)
            if (kq or {}).get("ok"):
                return stt.khoi_thoai(kq.get("text"), "WhatsApp")
        except Exception as e:  # noqa: BLE001 - fall back to handing over the file
            print(f"[whatsapp-personal] voice: {type(e).__name__}: {e}", file=sys.stderr)
        return ""

    async def _on_group(self, chat: str, ev: dict) -> int:
        """One group message, only when the owner turned groups on for this account."""
        if not self._groups_on():
            return 0
        if ev.get("from_me"):
            # The owner is talking in this group: the bot, which speaks as the owner, keeps out of it for a while.
            self._owner_spoke[chat] = time.time()
            return 0
        if self.chat_ids and chat not in self.chat_ids:
            return 0
        await self._report_group(chat, ev)
        if time.time() - self._owner_spoke.get(chat, 0) < GROUP_OWNER_QUIET or self._group_looping(chat):
            return 0
        text = await self._message_text(ev, chat)
        # A bare "[image]" or voice label: nothing to read. A "/word": commands are for a bot, and on WhatsApp the
        # group is talking to a person.
        if not text or only_a_label(ev, text) or text.startswith("/"):
            return 0
        await self._on_customer(chat, text, ev)
        return 1

    def _group_looping(self, chat: str) -> bool:
        """True when the bot answered this group GROUP_LOOP_GUARD times within GROUP_LOOP_WINDOW: likely two bots."""
        now = time.time()
        recent = [t for t in self._answers.get(chat, []) if now - t < GROUP_LOOP_WINDOW]
        self._answers[chat] = recent
        return len(recent) >= GROUP_LOOP_GUARD

    async def _report_group(self, chat: str, ev: dict) -> None:
        """Tell the core this group was seen, so a group not allowed yet waits on the bot card with an Allow button."""
        if not self.event_fn:
            return
        try:
            await self.event_fn("thay_nhom", {"chat_id": chat, "chat_title": str(ev.get("chat_name") or "")})
        except Exception as e:  # noqa: BLE001
            print(f"[whatsapp-personal group] {type(e).__name__}: {e}", file=sys.stderr)

    def _meta(self, chat: str, text: str, ev: dict) -> dict:
        if not ev.get("is_group"):
            name = str(ev.get("sender_name") or ev.get("chat_name") or ev.get("phone") or "").strip()
            return {
                "platform": CHANNEL, "chat_id": chat, "chat_type": "private", "chat_title": name,
                "user_name": name, "username": str(ev.get("phone") or ""), "user_id": chat,
                "message_id": str(ev.get("id") or ""), "bot_username": self.bot_username,
                "mentioned": False, "reply_to_bot": False, "network": "whatsapp",
            }
        sender = str(ev.get("from_id") or "")
        me = self._own_number()
        return {
            "platform": CHANNEL, "chat_id": chat, "chat_type": "group",
            "chat_title": str(ev.get("chat_name") or "").strip(),
            # In a group the sender is not the chat: quotas, takeover and the inbox key on the person.
            "user_name": str(ev.get("sender_name") or "").strip() or phone_of(sender),
            "username": phone_of(sender), "user_id": sender or chat,
            "message_id": str(ev.get("id") or ""), "bot_username": self.bot_username,
            # WhatsApp writes a tag into the text as "@<number>"; a tag by the hidden id (LID) is not seen here.
            "mentioned": bool(me and re.search(r"@" + re.escape(me) + r"(?!\d)", text)),
            "reply_to_bot": bool(ev.get("reply_to")) and f"{chat} {ev.get('reply_to')}" in self._bot_ids,
            "network": "whatsapp",
        }

    async def _on_customer(self, chat: str, text: str, ev: dict):
        if self._stop:
            return
        if self.chat_ids and chat not in self.chat_ids:
            return
        self.last_inbound = time.time()
        await self._dispatch(None, chat, text, self._meta(chat, text, ev))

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
            print(f"[whatsapp-personal staff] {type(e).__name__}: {e}", file=sys.stderr)

    # ---- Sending --------------------------------------------------------------------------------
    async def _send(self, client, chat, text, reply_markup=None, quote=""):
        ids = []
        self._sending[chat] = self._sending.get(chat, 0) + 1
        try:
            ok, err = await send_text(self.conn_id, chat, text, quote, ids)
        finally:
            self._bot_sent(chat, ids)
        if not ok:
            self.last_error = err
        return ok

    def _bot_sent(self, chat, ids) -> None:
        """A send of the bot ended: its message ids are the bot's, and the chat has one send fewer in flight."""
        for mid in ids:
            self._remember_bot_id(chat, mid)
        n = self._sending.get(chat, 0) - 1
        if n > 0:
            self._sending[chat] = n
        else:
            self._sending.pop(chat, None)

    async def send_text(self, chat, text):
        return await send_text(self.conn_id, chat, text)

    async def send_file(self, path, caption="", chat=None):
        ids = []
        self._sending[chat] = self._sending.get(chat, 0) + 1
        try:
            return await send_one_file(self.conn_id, chat, path, caption, ids)
        finally:
            self._bot_sent(chat, ids)

    async def _handle_turn(self, client, chat, text, meta=None):
        group = (meta or {}).get("chat_type") == "group"
        if group and self._group_looping(chat):
            print(f"[whatsapp-personal] loop guard: {GROUP_LOOP_GUARD} answers in this group lately, pausing there",
                  file=sys.stderr)
            return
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
            print(f"[whatsapp-personal turn failed] {type(e).__name__}: {e}", file=sys.stderr)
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
        # In a group the answer quotes the message it answers, so the group sees who it is for.
        quote = str((meta or {}).get("message_id") or "") if group else ""
        if group:
            self._answers.setdefault(chat, []).append(time.time())
        if str(reply or "").strip() or not files:
            await self._send(client, chat, reply, quote=quote)
        for f in files:
            fpath, fcap = (f.get("path"), f.get("caption", "")) if isinstance(f, dict) else (f, "")
            ok, err = await self.send_file(fpath, fcap, chat=chat)
            if not ok and not self.giau_trang_thai:
                await self._send(client, chat, f"⚠ {Path(str(fpath)).name}: {err}")

    # ---- Lifecycle --------------------------------------------------------------------------------
    async def _run(self):
        if not self.conn_id:
            self.status = "error"
            self.last_error = localefmt.chu("Chưa chọn tài khoản WhatsApp.", "No WhatsApp account picked.")
            return
        failures = 0
        while not self._stop:
            try:
                await self.poll_once()
                self.status = "polling"
                self.last_error = ""
                self.loi_danh_tinh = ""
                failures = 0
            except WhatsAppError as e:
                failures += 1
                self.last_error = str(e)
                # Logged out, banned, replaced or gone: it will not heal by itself, say so on the bot card.
                self.status = "error"
                self.loi_danh_tinh = str(e)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 - one bad look never kills the reader
                failures += 1
                self.last_error = f"{type(e).__name__}: {e}"
                print(f"[whatsapp-personal {self.conn_id}] {self.last_error}", file=sys.stderr)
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


Transport = WhatsAppPersonalBot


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
