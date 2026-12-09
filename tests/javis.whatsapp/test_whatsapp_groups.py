"""Groups and files from earlier messages in the WhatsApp personal inbox channel of javis.whatsapp, on a real Javis OS.

    JAVIS_OS_DIR=../javis-os python tests/javis.whatsapp/test_whatsapp_groups.py

No WhatsApp and no MCP process: the channel's `call` is a scripted stand-in for the CLI's tools. Checks:
1. Groups are a per-account setting, off by default: an account set up before groups existed still leaves them alone.
2. Turned on, a group message reaches the bot as a group, with the group's name and the SENDER's name and id, and the
   group is reported so it can wait on the bot card for the owner's Allow.
3. Calling the bot: "@<this number>" in the text, or a reply to a message Javis sent (remembered across a restart).
   Only the bot's own answers count, and only in their own chat: a reply to an id Javis sent in another chat, or to a
   message the owner sent from the inbox, is not a call.
4. In a group the account is a real person: no canned line, the bot keeps out after the owner wrote there (by hand or
   from the inbox), bare media labels and "/commands" are not answered, and the answer quotes the message it answers.
5. A reply to an earlier message whose file the channel downloaded brings that file into the turn again, also after a
   restart, as a line the core reads as an image.
6. Two chats sending a photo in the same millisecond into the shared download folder each keep their own photo.
7. A loop guard, not a sending cap: past GROUP_LOOP_GUARD answers in one group within GROUP_LOOP_WINDOW the bot pauses
   there, so two Javis numbers cannot answer each other without end. Private chats have no cap at all.
8. A file path in the saved state outside the download folder is not trusted.
"""
import types
import asyncio
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

STORE = Path(__file__).resolve().parents[2]
PACK = STORE / "packs" / "javis.whatsapp"
ROOT = Path(os.environ.get("JAVIS_OS_DIR") or (STORE.parent / "javis-os")).resolve()
SERVER = ROOT / "server"
if not (SERVER / "channels" / "__init__.py").is_file():
    raise SystemExit(f"Javis OS checkout not found at {ROOT} (set JAVIS_OS_DIR)")
if not (SERVER / "qr_login.py").is_file():
    print(f"skip: {ROOT} has no QR gate for packs (server/qr_login.py, Javis OS 0.681.0)")
    sys.exit(0)
sys.path.insert(0, str(SERVER))

STATE = tempfile.mkdtemp(prefix="javis-whatsapp-groups-")
os.environ["JAVIS_STATE_DIR"] = STATE

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (("  [" + str(extra)[:500] + "]") if extra and not cond else ""))
    if not cond:
        fails.append(name)


import channel_accounts  # noqa: E402
import channels  # noqa: E402
import mcp_store  # noqa: E402
import packs  # noqa: E402
import vision_input  # noqa: E402
from plugins_host import _digest_thu_muc  # noqa: E402

want = re.search(r'app: ">=([0-9.]+)"', (PACK / "javis-pack.yaml").read_text(encoding="utf-8")).group(1)
if packs._ver(packs._app_version()) < packs._ver(want):
    packs._app_version = lambda: want

dest = Path(STATE) / "packs" / "javis.whatsapp"
shutil.copytree(PACK, dest)
packs.LEDGER.write_text(json.dumps({"javis.whatsapp": {"enabled": True, "code_digest": _digest_thu_muc(dest)}}),
                        encoding="utf-8")
packs.invalidate()
channels.reload_registry()

m = channels.module("whatsapp_personal")
check("the channel loads from the pack", m is not None, channels.ids())
if m is None:
    sys.exit(1)

OWN = "84900000001"
home = Path(STATE) / "connector-home" / f"wa-{OWN}"
(home / ".javis-whatsapp").mkdir(parents=True)
CID, _err = mcp_store.add_connection("whatsapp-personal", {"label": "Shop", "config": {"home_dir": str(home),
                                                                                       "account_id": OWN}})
TOKEN = json.dumps({"connection": CID})

# ---- 1. the setting -----------------------------------------------------------------------------------------------
spec = channels.spec("whatsapp_personal")
check("the channel says it can stand in groups", spec.nl("nhom"))
keys = {s["key"]: s for s in m.account_settings_spec()}
check("groups are an account setting, off by default", keys.get("groups", {}).get("default") == 0, keys)
ok_on, _ = m.clean_settings({"groups": 1})
bad, why = m.clean_settings({"groups": 2})
check("the setting takes 0 or 1 only", ok_on == {"groups": 1} and bad is None and why, (ok_on, bad, why))

ACC_OFF, err = channel_accounts.create_account({"channel": "whatsapp_personal", "token": TOKEN})
ACC_ON, err2 = channel_accounts.create_account({"channel": "whatsapp_personal", "token": TOKEN, "meta": {"groups": 1}})
check("two channel accounts saved", ACC_OFF and ACC_ON, (err, err2))

# ---- the scripted MCP ---------------------------------------------------------------------------------------------
CALLS = []
FEED = {"latest": 5, "events": []}
REFUSE_QUOTE = {"on": False}
SENT = {"n": 0}


async def fake_call(conn_id, tool, args):
    CALLS.append((conn_id, tool, dict(args or {})))
    if tool == "whatsapp_get_updates":
        evs = [e for e in FEED["events"] if args.get("after_seq") is not None and e["seq"] > args["after_seq"]]
        return {"latest_seq": FEED["latest"], "events": evs, "connection": "open"}
    if tool == "whatsapp_send_message":
        if args.get("reply_to_id") and REFUSE_QUOTE["on"]:
            raise m.WhatsAppError("reply_to_id is not a message of this chat")
        SENT["n"] += 1
        return {"ok": True, "message_id": f"OUT{SENT['n']}"}
    if tool == "whatsapp_status":
        return {"state": "open", "number": OWN}
    raise AssertionError(tool)

m.call = fake_call

GROUP = "120363000000000001@g.us"
OTHER_GROUP = "120363000000000002@g.us"
THIRD_GROUP = "120363000000000003@g.us"
CAP_GROUP = "120363000000000004@g.us"
CHAT2 = "84955556666@s.whatsapp.net"
CHAT = "84911112222@s.whatsapp.net"
SENDER = "84933334444@s.whatsapp.net"
DL = Path(STATE) / "attachments"
DISPATCHED, EVENTS = [], []


def ev(seq, **kw):
    base = {"seq": seq, "id": f"M{seq}", "chat_id": GROUP, "chat_name": "Team ban hang", "is_group": True,
            "from_me": False, "by_javis": False, "from_id": SENDER, "sender_name": "Lan", "type": "text", "text": "hi"}
    base.update(kw)
    return base


def make_bot(account, precheck_fn=None):
    async def event(kind, data):
        EVENTS.append((kind, data))
    bot = m.Transport(TOKEN, "", None, event_fn=event, account_id=account, precheck_fn=precheck_fn,
                      download_dir=lambda chat: str(DL / chat.split("@")[0]))

    async def dispatch(client, chat, text, meta=None):
        DISPATCHED.append((chat, text, meta))
    bot._dispatch = dispatch
    return bot


async def feed(bot, *events):
    FEED["events"] = list(events)
    FEED["latest"] = max(e["seq"] for e in events)
    return await bot.poll_once()


async def scenario():
    # ---- 1. off by default --------------------------------------------------------------------------------------
    off = make_bot(ACC_OFF)
    off._seq = 5
    await feed(off, ev(6, text="Ai biet gia khong?"))
    check("groups off: a group message is left alone and nothing is reported", not DISPATCHED and not EVENTS,
          (DISPATCHED, EVENTS))

    # ---- 2. on: who said what, where --------------------------------------------------------------------------
    bot = make_bot(ACC_ON)
    bot._seq = 6
    n = await feed(bot, ev(7, text="Shop con ao size M khong?"))
    meta = DISPATCHED[-1][2] if DISPATCHED else {}
    check("groups on: the group message reaches the bot", n == 1 and DISPATCHED and DISPATCHED[-1][0] == GROUP,
          DISPATCHED)
    check("as a group, with the group's name", meta.get("chat_type") == "group" and meta.get("chat_title") == "Team ban hang",
          meta)
    check("with the sender's name, number and id (not the group's)",
          meta.get("user_name") == "Lan" and meta.get("username") == "84933334444" and meta.get("user_id") == SENDER,
          meta)
    check("the group is reported so it can wait for the owner's Allow",
          ("thay_nhom", {"chat_id": GROUP, "chat_title": "Team ban hang"}) in EVENTS, EVENTS)

    # ---- 3. calling the bot -----------------------------------------------------------------------------------
    async def short_answer(text, meta, progress):
        return "Da 150k a"
    bot.answer_fn = short_answer
    bot.giau_trang_thai = True
    CALLS.clear()
    await bot._handle_turn(None, GROUP, "gia?", {"chat_type": "group", "chat_id": GROUP, "message_id": "M7"})
    await bot._handle_turn(None, CHAT, "gia?", {"chat_type": "private", "chat_id": CHAT, "message_id": "P0"})
    out = [c for c in CALLS if c[1] == "whatsapp_send_message"]
    group_id, private_id = f"OUT{SENT['n'] - 1}", f"OUT{SENT['n']}"
    check("the bot answered in the group and in a private chat", len(out) == 2, out)
    DISPATCHED.clear()
    await feed(bot,
               ev(8, text="hello all"),
               ev(9, text=f"@{OWN} gia bao nhieu?"),
               ev(10, from_me=True, by_javis=True, id=group_id, text="Da 150k a"),
               ev(11, text="con mau do khong?", reply_to=group_id),
               ev(12, text="ok", reply_to="M8"),
               ev(13, text=f"@{OWN}5 ban kia"),
               ev(14, chat_id=CHAT, is_group=False, from_id=CHAT, from_me=True, by_javis=True, id=private_id,
                  text="Da 150k a"),
               ev(15, text="that a?", reply_to=private_id))
    got = {d[2]["message_id"]: d[2] for d in DISPATCHED}
    for k in ("M8", "M9", "M11", "M12", "M13", "M15"):
        got.setdefault(k, {})
    check("a plain message does not call the bot", got["M8"].get("mentioned") is False and got["M8"].get("reply_to_bot") is False,
          got.get("M8"))
    check("'@<this number>' in the text is a tag", got["M9"].get("mentioned") is True, got.get("M9"))
    check("a longer number that starts with it is not", got["M13"].get("mentioned") is False, got.get("M13"))
    check("a reply to a message Javis sent calls the bot", got["M11"].get("reply_to_bot") is True, got.get("M11"))
    check("a reply to somebody else's message does not", got["M12"].get("reply_to_bot") is False, got.get("M12"))
    check("the bot's own echo does not count as the owner speaking", "M11" in [d[2]["message_id"] for d in DISPATCHED],
          DISPATCHED)
    check("an id the bot sent in another chat does not make a group reply a call",
          got["M15"].get("message_id") == "M15" and got["M15"].get("reply_to_bot") is False, got.get("M15"))

    again = make_bot(ACC_ON)
    DISPATCHED.clear()
    await feed(again, ev(16, text="that mau do?", reply_to=group_id))
    check("the bot's own message ids survive a restart", DISPATCHED and DISPATCHED[-1][2].get("reply_to_bot") is True,
          DISPATCHED)

    DISPATCHED.clear()
    await feed(again,
               ev(17, chat_id=THIRD_GROUP, from_me=True, by_javis=True, id="INBOX1", text="De em gui gia"),
               ev(18, chat_id=THIRD_GROUP, text=f"@{OWN} ok chua?", reply_to="INBOX1"),
               ev(19, chat_id=OTHER_GROUP, text="hoi chut"))
    check("a message the owner sent from the inbox is the owner speaking: the bot keeps out of that group",
          [d[0] for d in DISPATCHED] == [OTHER_GROUP], DISPATCHED)

    again.__dict__.setdefault("_sending", {})[GROUP] = 1    # the bot's send is still in flight when its echo is read
    DISPATCHED.clear()
    await feed(again,
               ev(20, from_me=True, by_javis=True, id="INFLIGHT", text="Da co a"),
               ev(21, text="vay a?", reply_to="INFLIGHT"))
    again.__dict__["_sending"].pop(GROUP, None)
    check("an echo read while the bot's own send is in flight is the bot's, not the owner's",
          DISPATCHED and DISPATCHED[-1][2].get("reply_to_bot") is True, DISPATCHED)

    # ---- 4. a real person in the group ------------------------------------------------------------------------
    DISPATCHED.clear()
    await feed(again,
               ev(22, type="image", text="[image]"),
               ev(23, type="voice", text="[voice message 0:12]"),
               ev(24, text="/help"),
               ev(25, type="image", text="[image] mau nay con khong"))
    texts = [d[1] for d in DISPATCHED]
    check("bare media labels and /commands are not answered in a group, a caption is", texts == ["[image] mau nay con khong"],
          texts)

    DISPATCHED.clear()
    await feed(again,
               ev(26, from_me=True, text="De em xem lai"),
               ev(27, text=f"@{OWN} sao roi?"),
               ev(28, chat_id=OTHER_GROUP, chat_name="Nhom khac", text="hoi chut"))
    check("after the owner wrote in a group by hand the bot keeps out of that group only",
          [d[0] for d in DISPATCHED] == [OTHER_GROUP], DISPATCHED)

    def precheck(text, meta=None):
        return {"reply": "Nhom nay chua duoc bat cho em."}
    pbot = make_bot(ACC_ON, precheck_fn=precheck)
    check("the core's canned line is dropped in a group (silent, still blocked)",
          pbot.precheck_fn("x", {"chat_type": "group", "chat_id": GROUP}) == {})
    check("and kept in a private chat", pbot.precheck_fn("x", {"chat_type": "private", "chat_id": CHAT}) ==
          {"reply": "Nhom nay chua duoc bat cho em."})

    async def answer(text, meta, progress):
        return "**Gia** 150k\n[tach_tin]\nCam on chi"
    turn = m.Transport(TOKEN, "", answer, account_id=ACC_ON, giau_trang_thai=True, download_dir=lambda chat: str(DL))
    gmeta = {"chat_type": "group", "chat_id": GROUP, "message_id": "Q1"}
    CALLS.clear()
    await turn._handle_turn(None, GROUP, "gia?", gmeta)
    sends = [c[2] for c in CALLS if c[1] == "whatsapp_send_message"]
    check("in a group the answer quotes the message it answers, on its first part only",
          len(sends) == 2 and sends[0].get("reply_to_id") == "Q1" and "reply_to_id" not in sends[1], sends)
    CALLS.clear()
    REFUSE_QUOTE["on"] = True
    await turn._handle_turn(None, GROUP, "gia?", gmeta)
    REFUSE_QUOTE["on"] = False
    sends = [c[2] for c in CALLS if c[1] == "whatsapp_send_message"]
    check("when WhatsApp no longer has that message, the answer still goes out, unquoted",
          [s.get("reply_to_id") for s in sends] == ["Q1", None, None] and sends[1]["text"] == "*Gia* 150k", sends)
    CALLS.clear()
    await turn._handle_turn(None, CHAT, "gia?", {"chat_type": "private", "chat_id": CHAT, "message_id": "P1"})
    sends = [c[2] for c in CALLS if c[1] == "whatsapp_send_message"]
    check("a private answer quotes nothing", sends and all("reply_to_id" not in s for s in sends), sends)

    # ---- 5. a file from an earlier message ----------------------------------------------------------------------
    photo = Path(STATE) / "media-src.jpg"
    photo.write_bytes(b"\xff\xd8\xff" + b"0" * 32)
    pdf = Path(STATE) / "media-src.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    priv = make_bot(ACC_OFF)
    DISPATCHED.clear()
    await feed(priv,
               ev(30, chat_id=CHAT, is_group=False, chat_name="Chi Hoa", from_id=CHAT, id="IMG1", type="image",
                  text="[image]", media=str(photo)),
               ev(31, chat_id=CHAT, is_group=False, chat_name="Chi Hoa", from_id=CHAT, id="DOC1", type="file",
                  text="[file: bang gia.pdf]", media=str(pdf)))
    first = re.search(r"(/\S+?\.jpg)\]", DISPATCHED[0][1]) if DISPATCHED else None
    later = make_bot(ACC_OFF)
    DISPATCHED.clear()
    await feed(later,
               ev(32, chat_id=CHAT, is_group=False, chat_name="Chi Hoa", from_id=CHAT, text="cai nay bao nhieu?",
                  reply_to="IMG1"),
               ev(33, chat_id=CHAT, is_group=False, chat_name="Chi Hoa", from_id=CHAT, text="file nay la gi?",
                  reply_to="DOC1"),
               ev(34, chat_id=CHAT, is_group=False, chat_name="Chi Hoa", from_id=CHAT, text="con hang khong?",
                  reply_to="NOPE"))
    t = [d[1] for d in DISPATCHED]
    rest, images = vision_input.take_image_markers(t[0] if t else "", DL)
    check("a reply to an earlier photo brings that photo into the turn (after a restart too)",
          first and len(t) == 3 and t[0].startswith("cai nay bao nhieu?") and images == [first.group(1)], (t, images))
    check("and the core reads it as an image, leaving the words", rest.strip() == "cai nay bao nhieu?", rest)
    check("a reply to an earlier file brings the file line",
          len(t) > 1 and "file nay la gi?" in t[1] and re.search(r"downloaded to: \S+\.pdf\]|đã tải về: \S+\.pdf\]", t[1]),
          t)
    check("a reply to a message without a known file stays as written", len(t) > 2 and t[2] == "con hang khong?", t)

    # ---- 6. one shared download folder, two chats, one millisecond ----------------------------------------------
    shared = Path(STATE) / "inbox" / "khach"
    pa, pb = Path(STATE) / "a.jpg", Path(STATE) / "b.jpg"
    pa.write_bytes(b"\xff\xd8\xff" + b"A" * 32)
    pb.write_bytes(b"\xff\xd8\xff" + b"B" * 32)
    sbot = make_bot(ACC_OFF)
    sbot.download_dir = lambda chat: str(shared)
    real_time = m.time
    m.time = types.SimpleNamespace(time=lambda: 1765000000.0, monotonic=real_time.monotonic)
    try:
        await feed(sbot,
                   ev(40, chat_id=CHAT, is_group=False, from_id=CHAT, id="PA", type="image", text="[image]", media=str(pa)),
                   ev(41, chat_id=CHAT2, is_group=False, from_id=CHAT2, id="PB", type="image", text="[image]",
                      media=str(pb)))
    finally:
        m.time = real_time
    DISPATCHED.clear()
    await feed(sbot,
               ev(42, chat_id=CHAT, is_group=False, from_id=CHAT, text="cai nay?", reply_to="PA"),
               ev(43, chat_id=CHAT2, is_group=False, from_id=CHAT2, text="cai nay?", reply_to="PB"))
    seen = {}
    for chat, text, _meta in DISPATCHED:
        imgs = vision_input.take_image_markers(text, shared)[1]
        seen[chat] = Path(imgs[0]).read_bytes()[3:4] if imgs else b""
    check("two chats' photos copied in the same millisecond stay apart: each reply shows its own photo",
          seen == {CHAT: b"A", CHAT2: b"B"}, seen)

    # ---- 7. two Javis numbers in one group -----------------------------------------------------------------------
    cap = m.GROUP_LOOP_GUARD
    check("the group loop guard is generous, not a sending cap", cap >= 20 and m.GROUP_LOOP_WINDOW <= 600,
          (cap, m.GROUP_LOOP_WINDOW))
    check("no other answer cap is left in the channel", not [n for n in dir(m) if "CAP" in n.upper() and n.isupper()],
          [n for n in dir(m) if "CAP" in n.upper()])
    capbot = make_bot(ACC_ON)
    capbot.answer_fn = short_answer
    capbot.giau_trang_thai = True
    CALLS.clear()
    for i in range(cap + 2):
        await capbot._handle_turn(None, CAP_GROUP, "gia?", {"chat_type": "group", "chat_id": CAP_GROUP,
                                                            "message_id": f"C{i}"})
    sent = [c for c in CALLS if c[1] == "whatsapp_send_message" and c[2]["chat_id"] == CAP_GROUP]
    check(f"the loop guard pauses a group after {cap} answers in a while", len(sent) == cap, len(sent))
    DISPATCHED.clear()
    await feed(capbot,
               ev(50, chat_id=CAP_GROUP, text=f"@{OWN} nua di"),
               ev(51, chat_id=OTHER_GROUP, text=f"@{OWN} con khong?"))
    check("past the guard that group waits, other groups do not", [d[0] for d in DISPATCHED] == [OTHER_GROUP],
          DISPATCHED)
    CALLS.clear()
    for i in range(cap * 3):
        await capbot._handle_turn(None, CHAT, "gia?", {"chat_type": "private", "chat_id": CHAT, "message_id": f"Q{i}"})
    sent = [c for c in CALLS if c[1] == "whatsapp_send_message" and c[2]["chat_id"] == CHAT]
    check(f"a private chat has no cap: {cap * 3} answers in a row all go out", len(sent) == cap * 3, len(sent))

    # ---- 8. a doctored state file ---------------------------------------------------------------------------------
    outside = Path(STATE) / "secret.jpg"
    outside.write_bytes(b"\xff\xd8\xff" + b"S" * 32)
    sf = capbot._state_file()
    st = json.loads(sf.read_text(encoding="utf-8"))
    st.setdefault("files", {})[f"{CHAT} EVIL1"] = str(outside)
    sf.write_text(json.dumps(st), encoding="utf-8")
    vbot = make_bot(ACC_OFF)
    DISPATCHED.clear()
    await feed(vbot, ev(60, chat_id=CHAT, is_group=False, from_id=CHAT, text="cai nay?", reply_to="EVIL1"))
    check("a saved file outside the download folder is not brought into a turn",
          [d[1] for d in DISPATCHED] == ["cai nay?"], DISPATCHED)

    r = await m.verify_token(m.prepare_token(TOKEN)["token"])
    check("the account form says the account can stand in groups", r.get("ok") and r.get("vao_duoc_nhom") is True, r)


asyncio.run(scenario())
print()
print(f"{len(fails)} failed" if fails else "all passed")
sys.exit(1 if fails else 0)
