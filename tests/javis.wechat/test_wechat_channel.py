"""The WeChat personal inbox channel of javis.wechat (channels/wechat_personal.py), on a real Javis OS.

    JAVIS_OS_DIR=../javis-os python tests/javis.wechat/test_wechat_channel.py

No WeChat and no MCP process: the channel's `call` is replaced by a scripted stand-in for the CLI's tools
(`wechat_get_updates`, `wechat_send_message`, `wechat_send_file`, `wechat_status`). The pack is copied into a
temporary state dir and consented like the installer does. Checks:
1. The channel loads from the pack with its logo, private chats only, and its account picker lists the scanned
   accounts without their session folder.
2. The first look only takes the starting number (a new bot never answers old chats).
3. Customer text and images go to the bot (the image copied where Javis keeps attachments), the owner typing on the
   phone goes to the inbox as staff. Javis's own echo, groups, File Transfer, friend requests and WeChat's own
   system lines are left alone.
4. A restart reads on from the saved number: nothing is answered twice.
5. An account WeChat signed out stops with the way back on the bot card, in the owner's words.
6. Sending: markdown is flattened to plain text, the bot's split marks become several messages, a file is copied
   into the account's outbox, sent from there and removed, and its caption follows as a message.
7. The account form: a missing connection is refused, a signed-out one is refused with the way back, a scanned one
   is accepted with its WeChat name.
"""
import asyncio
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

STORE = Path(__file__).resolve().parents[2]
PACK = STORE / "packs" / "javis.wechat"
ROOT = Path(os.environ.get("JAVIS_OS_DIR") or (STORE.parent / "javis-os")).resolve()
SERVER = ROOT / "server"
if not (SERVER / "channels" / "__init__.py").is_file():
    raise SystemExit(f"Javis OS checkout not found at {ROOT} (set JAVIS_OS_DIR)")
if not (SERVER / "qr_login.py").is_file():
    print(f"skip: {ROOT} has no QR gate for packs (server/qr_login.py, Javis OS 0.681.0)")
    sys.exit(0)
sys.path.insert(0, str(SERVER))

STATE = tempfile.mkdtemp(prefix="javis-wechat-channel-")
os.environ["JAVIS_STATE_DIR"] = STATE

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (("  [" + str(extra)[:500] + "]") if extra and not cond else ""))
    if not cond:
        fails.append(name)


import re  # noqa: E402

import channels  # noqa: E402
import mcp_store  # noqa: E402
import packs  # noqa: E402
from plugins_host import _digest_thu_muc  # noqa: E402

# A checkout with the gate but no release number for it yet reads as the version the gate ships in.
want = re.search(r'app: ">=([0-9.]+)"', (PACK / "javis-pack.yaml").read_text(encoding="utf-8")).group(1)
if packs._ver(packs._app_version()) < packs._ver(want):
    packs._app_version = lambda: want

dest = Path(STATE) / "packs" / "javis.wechat"
shutil.copytree(PACK, dest)
packs.LEDGER.write_text(json.dumps({"javis.wechat": {"enabled": True, "code_digest": _digest_thu_muc(dest)}}),
                        encoding="utf-8")
packs.invalidate()
channels.reload_registry()

m = channels.module("wechat_personal")
check("the channel loads from the pack", m is not None, channels.ids())
if m is None:
    sys.exit(1)
spec = channels.spec("wechat_personal")
check("tagged with its pack, private chats only, sends text and files",
      spec.pack == "javis.wechat" and not spec.nl("nhom") and spec.nl("gui_chu") and spec.nl("gui_file"))
ui = {k["id"]: k for k in channels.cho_giao_dien()}.get("wechat_personal") or {}
check("the dashboard gets its WeChat logo", "<path" in ui.get("logo_svg", ""), ui.get("logo_svg", "")[:80])

# Two scanned accounts, as qr_login would save them.
homes = {}
for label, phone in (("Shop chinh", "1000000001"), ("Nick phu", "1000000002")):
    h = Path(STATE) / "connector-home" / f"wx-{phone}"
    (h / ".javis-wechat").mkdir(parents=True)
    cid, err = mcp_store.add_connection("wechat-personal", {"label": label, "config": {"home_dir": str(h), "account_id": phone}})
    homes[cid] = h
CID = next(iter(homes))
pub = m.public_connections()
check("the account picker lists both accounts", sorted(c["account"] for c in pub) == ["1000000001", "1000000002"], pub)
check("and nothing else about them (no env, no session folder)", all(set(c) == {"id", "label", "account"} for c in pub), pub)

# ---- the scripted MCP ----------------------------------------------------------------------------------------------
CALLS = []
FEED = {"latest": 5, "events": [], "connection": "open", "error": ""}


async def fake_call(conn_id, tool, args):
    CALLS.append((conn_id, tool, dict(args or {})))
    if tool == "wechat_get_updates":
        if args.get("after_seq") is None:
            return {"latest_seq": FEED["latest"], "events": [], "connection": FEED["connection"], "error": FEED["error"]}
        evs = [e for e in FEED["events"] if e["seq"] > args["after_seq"]]
        return {"latest_seq": FEED["latest"], "events": evs, "connection": FEED["connection"], "error": FEED["error"]}
    if tool == "wechat_send_message":
        return {"ok": True, "message_id": "X"}
    if tool == "wechat_send_file":
        p = Path(args["path"])
        CALLS[-1][2]["existed"] = p.is_file() and p.parent.name == "outbox"
        CALLS[-1][2]["keys"] = sorted(args)
        return {"ok": True}
    if tool == "wechat_status":
        return {"state": FEED["connection"], "account": "1000000001", "name": "Shop Hoa", "error": FEED["error"] or None}
    raise AssertionError(tool)

m.call = fake_call

DISPATCHED, STAFF = [], []
DL = Path(STATE) / "attachments"


def make_bot():
    async def staff(kind, data):
        STAFF.append((kind, data))
    bot = m.Transport(json.dumps({"connection": CID}), "", None, event_fn=staff, account_id="acc-1",
                      download_dir=lambda chat: str(DL / chat.split("@")[0]))

    async def dispatch(client, chat, text, meta=None):
        DISPATCHED.append((chat, text, meta))
    bot._dispatch = dispatch
    return bot


CHAT = "wx_0123456789abcdef"
media = Path(STATE) / "media-src.jpg"
media.write_bytes(b"\xff\xd8\xff" + b"0" * 32)


def ev(seq, **kw):
    base = {"seq": seq, "id": f"M{seq}", "chat_id": CHAT, "chat_name": "Chi Hoa", "is_group": False, "is_person": True,
            "from_me": False, "by_javis": False, "from": "Chi Hoa", "type": "text", "text": "hi"}
    base.update(kw)
    return base


async def scenario():
    bot = make_bot()
    n = await bot.poll_once()
    check("first look: only the starting number, nothing answered", n == 0 and bot._seq == 5 and not DISPATCHED, bot._seq)
    FEED["events"] = [
        ev(6, text="Ao nay con size M khong?"),
        ev(7, from_me=True, by_javis=True, text="Da con a"),
        ev(8, from_me=True, text="De chi gui anh that cho em nhe"),
        ev(9, chat_id="room_0123456789abcdef", is_group=True, is_person=False, text="group chat"),
        ev(10, type="image", text="[image]", media=str(media)),
        ev(11, chat_id="filehelper", is_person=False, from_me=True, text="note to self"),
        ev(12, chat_id="fmessage", is_person=False, type="friend_request", text="[friend request from Lan: hi]"),
        ev(13, type="system", text="You've added Chi Hoa as a friend."),
        ev(14, type="call", text="[voice or video call]"),
    ]
    FEED["latest"] = 14
    n = await bot.poll_once()
    check("two customer messages go to the bot", n == 2 and len(DISPATCHED) == 2, DISPATCHED)
    check("text arrives as written, with the customer's name",
          DISPATCHED[0][1] == "Ao nay con size M khong?" and DISPATCHED[0][2]["user_name"] == "Chi Hoa"
          and DISPATCHED[0][2]["chat_type"] == "private" and DISPATCHED[0][2]["platform"] == "wechat_personal",
          DISPATCHED[0])
    img = DISPATCHED[1][1]
    copied = re.search(r"(/\S+?\.jpg)\]", img)
    check("an image is copied where Javis keeps attachments and named in the message",
          copied and Path(copied.group(1)).is_file() and str(DL) in copied.group(1), img)
    check("the owner typing on the phone reaches the inbox as staff (the bot steps aside)",
          len(STAFF) == 1 and STAFF[0][0] == "staff_sent" and "anh that" in STAFF[0][1]["text"], STAFF)
    check("Javis's own echo and the group message are left alone", all("group chat" not in d[1] and "Da con a" not in d[1] for d in DISPATCHED))
    check("File Transfer, friend requests, system lines and calls never reach the bot or the inbox",
          len(STAFF) == 1 and not [d for d in DISPATCHED if "note to self" in d[1] or "friend" in d[1] or "call" in d[1]], (STAFF, DISPATCHED))
    check("the reading number is saved", json.loads(bot._state_file().read_text())["seq"] == 14)

    again = make_bot()
    n = await again.poll_once()
    check("a restart reads on from the saved number: nothing answered twice", n == 0 and len(DISPATCHED) == 2)

    FEED["connection"], FEED["error"] = "logged_out", "WeChat ended this web session (code 1101): call wechat_relogin"
    again.start()
    await asyncio.sleep(0.3)
    check("a signed-out account stops with the way back on the bot card, not the tool's name",
          again.status == "error" and "đăng nhập lại WeChat" in again.loi_danh_tinh and "wechat_relogin" not in again.loi_danh_tinh,
          (again.status, again.loi_danh_tinh))
    again.stop()
    r = await m.verify_token(json.dumps({"connection": CID}))
    check("the account form refuses a signed-out account with the same way back", r.get("ok") is False and "QR" in r.get("error", ""), r)
    FEED["connection"], FEED["error"] = "open", ""

    CALLS.clear()
    ok, err = await m.gui({"token": json.dumps({"connection": CID})}, CHAT,
                          "**Gia** 150k nha\n- ao do, xem [mau](https://shop.example/ao)\n[tach_tin]\nCam on `chi`")
    sends = [c for c in CALLS if c[1] == "wechat_send_message"]
    check("the inbox reply goes out as plain text", ok and sends and sends[0][2]["text"] == "Gia 150k nha\n\u2022 ao do, xem mau (https://shop.example/ao)", sends)
    long = await m.gui({"token": json.dumps({"connection": CID})}, CHAT, "a " * 2500)
    check("a long answer is cut under what the MCP accepts", long[0] and all(len(c[2]["text"]) <= 1800 for c in CALLS if c[1] == "wechat_send_message"))
    CALLS[:] = [c for c in CALLS if len(c[2].get("text", "")) < 1000]
    sends = [c for c in CALLS if c[1] == "wechat_send_message"]
    check("the bot's split mark makes two messages", len(sends) == 2 and sends[1][2]["text"] == "Cam on chi", sends)

    CALLS.clear()
    pdf = Path(STATE) / "bang gia.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    ok, err = await m.send_file({"token": json.dumps({"connection": CID})}, CHAT, str(pdf), "Bang gia")
    f = [c for c in CALLS if c[1] == "wechat_send_file"]
    box = homes[CID] / ".javis-wechat" / "outbox"
    check("a file goes out from the account's outbox", ok and f and f[0][2]["existed"] and str(box) in f[0][2]["path"], (ok, err, f))
    check("WeChat has no caption on a file: it follows as a message",
          f[0][2]["keys"] == ["chat_id", "path"] and [c[2]["text"] for c in CALLS if c[1] == "wechat_send_message"] == ["Bang gia"], CALLS)
    check("and the outbox copy is removed afterwards", not any(box.iterdir()), list(box.iterdir()))

    # A real turn through the core's queue (no stand-in for _dispatch): the bot's answer and its image go out.
    CALLS.clear()
    photo = Path(STATE) / "ao-do.jpg"
    photo.write_bytes(b"\xff\xd8\xff" + b"1" * 16)
    asked = []

    async def answer(text, meta, progress):
        asked.append((text, meta.get("chat_id")))
        return {"text": "Dạ size M còn ạ", "files": [{"path": str(photo), "caption": "Mẫu áo đỏ"}]}
    real = m.Transport(json.dumps({"connection": CID}), "", answer, account_id="acc-1", giau_trang_thai=True,
                       download_dir=lambda chat: str(DL))
    real._seq = 14
    FEED["events"].append(ev(15, text="Con size M khong shop"))
    FEED["latest"] = 15
    await real.poll_once()
    for _ in range(50):
        if any(c[1] == "wechat_send_message" and c[2]["text"] == "Mẫu áo đỏ" for c in CALLS):
            break
        await asyncio.sleep(0.1)
    texts = [c[2]["text"] for c in CALLS if c[1] == "wechat_send_message"]
    files = [c for c in CALLS if c[1] == "wechat_send_file"]
    check("a real turn: the bot is asked with the customer's words", asked == [("Con size M khong shop", CHAT)], asked)
    check("its answer goes back to that chat, then the image's words", texts == ["Dạ size M còn ạ", "Mẫu áo đỏ"], CALLS)
    check("and its image goes out from the outbox", files and files[0][2]["existed"] and files[0][2]["chat_id"] == CHAT, files)

    r = await m.verify_token(json.dumps({"connection": "nope"}))
    check("the account form refuses a connection that is not on the Connections page", r.get("ok") is False, r)
    r = await m.verify_token(m.prepare_token(json.dumps({"connection": CID}))["token"])
    check("and accepts a scanned one, with its WeChat name", r.get("ok") and r["meta"] == {"wechat_name": "Shop Hoa"}, r)


asyncio.run(scenario())
print()
print(f"{len(fails)} failed" if fails else "all passed")
sys.exit(1 if fails else 0)
