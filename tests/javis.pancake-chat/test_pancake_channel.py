"""The Pancake inbox channel of javis.pancake-chat (channels/pancake.py + plugins/pancake-inbox), on a real Javis OS.

    JAVIS_OS_DIR=../javis-os python tests/javis.pancake-chat/test_pancake_channel.py

No network: a fake Pancake API on 127.0.0.1 stands in for pages.fm (JAVIS_PANCAKE_API, loopback only). The pack is
copied into a temporary state dir and consented like the installer does, then checked through Javis's own routes and
the transport itself:
1. The channel loads from the pack, with its logo, its declared form and the network select.
2. Page id prefix -> network (Shopee, TikTok Shop, TikTok, Facebook...).
3. The plugin's Check page route answers one option with the network, and never echoes the token on a refusal.
4. An account is created through POST /channels/accounts; a Facebook page needs the duplicate acknowledgement.
5. The poller: the first look is history (nothing answered), a new customer message is answered once, Javis's own
   reply is not taken for a staff reply, a staff reply goes to the inbox as staff, the page's auto message is kept as context,
   a photo is downloaded, and a restart neither answers again nor misses the next message.
6. Replying from the inbox (gui, send_file), settings validation, a bad token stops the poller with a clear error.
9. Comments (1.3.0): old comments are history when comments switch on, a new comment becomes a `cmt:` thread with its
   post card, "reply" mode answers under the comment, "inbox" mode only records it, the owner's Reply goes under the
   comment named or the newest one, and "off" stops reading them.
10. Webhook (1.3.0): the form shows an optional address, a wrong secret is refused, the right one wakes the page's
    poller at once (through the public plugin route, no cookie), and a pasted pages.fm link gives the Page ID.
"""
import asyncio
import json
import os
import shutil
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

STORE = Path(__file__).resolve().parents[2]
PACK = STORE / "packs" / "javis.pancake-chat"
ROOT = Path(os.environ.get("JAVIS_OS_DIR") or (STORE.parent / "javis-os")).resolve()
SERVER = ROOT / "server"
if not (SERVER / "channels" / "__init__.py").is_file():
    raise SystemExit(f"Javis OS checkout not found at {ROOT} (set JAVIS_OS_DIR)")
sys.path.insert(0, str(SERVER))

STATE = tempfile.mkdtemp(prefix="javis-pancake-channel-")
os.environ["JAVIS_STATE_DIR"] = STATE
# Javis OS 2026-12-04 (#2108): a live bot waits a random few seconds before it sends, on top of waiting for the customer
# to finish typing. Part 7 drives a live bot and gives the reply 15 seconds, so the random wait made it fail about one
# run in two. Javis OS's own tests skip that wait the same way (tests/python/_paths.py); this test checks the reply,
# not the wait. Set before chatbot_runtime is imported: it reads the flag once.
os.environ["JAVIS_NO_REPLY_DELAY"] = "1"

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (("  [" + str(extra)[:500] + "]") if extra and not cond else ""))
    if not cond:
        fails.append(name)


# ---- Fake Pancake ---------------------------------------------------------------------------------------------------
SHOP = "spo_778899"
FB = "1029384756"
TOKENS = {SHOP: "tok-shop-SECRET", FB: "tok-fb-SECRET"}
DB = {"convs": {}, "msgs": {}, "n": 0, "uploads": 0, "calls": []}
CLOCK = [1700000000]


def iso(t):
    import datetime
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000000")


def tick(s=5):
    CLOCK[0] += s
    return CLOCK[0]


def add_msg(page, conv, frm, text="", attachments=None, customer=("cus-1", "Chị Hoa"), at=None):
    """`at`: the message's own time when it reaches Pancake late (older than messages already there)."""
    DB["n"] += 1
    mid = f"m{DB['n']}"
    t = tick() if at is None else at
    key = (page, conv)
    DB["msgs"].setdefault(key, []).append({
        "id": mid, "conversation_id": conv, "page_id": page, "type": "INBOX", "message": f"<div>{text}</div>",
        "original_message": text, "inserted_at": iso(t), "from": frm, "attachments": attachments or []})
    # A late message still moves the chat on: Pancake writes it now, whatever time the message carries.
    DB["convs"].setdefault(page, {})[conv] = {"id": conv, "type": "INBOX", "page_id": page,
                                              "updated_at": iso(t if at is None else tick()),
                                              "from": {"id": customer[0], "name": customer[1]}, "snippet": text}
    return mid


def add_comment(page, conv, frm, text, post_id, customer=("cus-7", "Anh Tuấn"), parent=None):
    """A comment in comment thread `conv` (`{post}_{comment}`), as Pancake lists it (type COMMENT)."""
    DB["n"] += 1
    mid = f"cm{DB['n']}"
    t = tick()
    DB["msgs"].setdefault((page, conv), []).append({
        "id": mid, "conversation_id": conv, "page_id": page, "type": "COMMENT", "message": f"<div>{text}</div>",
        "original_message": text, "inserted_at": iso(t), "from": frm, "attachments": [], "parent_id": parent,
        "is_removed": False})
    DB["convs"].setdefault(page, {})[conv] = {"id": conv, "type": "COMMENT", "page_id": page, "post_id": post_id,
                                              "updated_at": iso(t), "from": {"id": customer[0], "name": customer[1]},
                                              "snippet": text}
    return mid


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _route(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        parts = u.path.strip("/").split("/")
        DB["calls"].append((self.command, u.path))
        if u.path == "/img.jpg":
            b = b"\xff\xd8\xff" + b"0" * 64
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
            return None
        # /api/public_api/<v>/pages/<page>/...
        if parts[:2] != ["api", "public_api"] or len(parts) < 5:
            return self._json(404, {"success": False})
        page = parts[4]
        if TOKENS.get(page) != (q.get("page_access_token") or [""])[0]:
            return self._json(200, {"success": False, "message": "invalid page_access_token"})
        rest = parts[5:]
        if rest == ["conversations"] and self.command == "GET":
            DB.setdefault("list_types", []).append((q.get("type") or [""])[0])
            convs = sorted(DB["convs"].get(page, {}).values(), key=lambda c: c["updated_at"], reverse=True)
            want = (q.get("type") or [""])[0]
            if want:
                convs = [c for c in convs if c["type"] == want]
            return self._json(200, {"success": True, "conversations": convs[:60]})
        if rest == ["posts"] and self.command == "GET":
            ids = (q.get("post_ids") or [""])[0].split(",")
            return self._json(200, {"success": True, "posts": [
                {"id": i, "message": "Áo thun cotton mới về, đủ size", "attachments": {"data": [
                    {"type": "photo", "target": {"id": "x", "thumbnail": "https://content.pancake.vn/a.jpg"}}]}}
                for i in ids if i]})
        if len(rest) == 3 and rest[0] == "conversations" and rest[2] == "messages":
            conv = rest[1]
            if self.command == "GET":
                ms = sorted(DB["msgs"].get((page, conv), []), key=lambda m: m["inserted_at"], reverse=True)[:30]
                c = DB["convs"].get(page, {}).get(conv) or {}
                return self._json(200, {"success": True, "messages": ms, "conv_from": c.get("from") or {}})
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            DB.setdefault("sent", []).append((page, conv, body))
            if body.get("action") == "reply_comment":
                post = DB["convs"][page][conv].get("post_id")
                mid = add_comment(page, conv, {"id": page, "uid": "u-owner", "admin_name": "Owner"},
                                  body.get("message") or "", post, parent=body.get("message_id"),
                                  customer=(DB["convs"][page][conv]["from"]["id"],
                                            DB["convs"][page][conv]["from"]["name"]))
                return self._json(200, {"success": True, "id": mid})
            # What the public API sends comes back attributed to the token's owner (worst case for the poller).
            mid = add_msg(page, conv, {"id": page, "uid": "u-owner", "admin_name": "Owner"},
                          body.get("message") or "", customer=(DB["convs"][page][conv]["from"]["id"],
                                                                DB["convs"][page][conv]["from"]["name"]))
            return self._json(200, {"success": True, "id": mid})
        if rest == ["upload_contents"]:
            n = int(self.headers.get("Content-Length") or 0)
            self.rfile.read(n)
            DB["uploads"] += 1
            return self._json(200, {"success": True, "id": f"content-{DB['uploads']}"})
        return self._json(404, {"success": False})

    do_GET = _route
    do_POST = _route


srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_address[1]}"
os.environ["JAVIS_PANCAKE_API"] = BASE + "/api/public_api"

# ---- Install the pack like the installer does -----------------------------------------------------------------------
import main  # noqa: E402
import packs  # noqa: E402
import channels  # noqa: E402
import channel_accounts  # noqa: E402
from plugins_host import _digest_thu_muc  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

dest = Path(STATE) / "packs" / "javis.pancake-chat"
shutil.copytree(PACK, dest)
packs.LEDGER.write_text(json.dumps({"javis.pancake-chat": {"enabled": True, "code_digest": _digest_thu_muc(dest)}}))
packs.invalidate()
channels.reload_registry()

s = channels.spec("pancake")
check("1. pack channel loaded", s is not None and s.pack == "javis.pancake-chat", channels.ids())
m = channels.module("pancake")
ui = {k["id"]: k for k in channels.cho_giao_dien()}.get("pancake") or {}
check("1. logo survives the SVG filter", bool(ui.get("logo_svg")) and "<circle" in ui["logo_svg"], ui.get("logo_svg"))
tf = ui.get("token_form") or {}
keys = [f["key"] for f in tf.get("fields") or []]
check("1. declared form: page_id, token, page select", keys == ["page_id", "page_access_token", "page"], keys)
sel = (tf.get("fields") or [{}, {}, {}])[2]
check("1. the select loads from the plugin and carries the network",
      (sel.get("options") or {}).get("url") == "/ext/pancake-inbox/check"
      and sel["options"].get("network") == "network" and sel["options"].get("from") == ["page_id", "page_access_token"]
      and sel.get("send") is False, sel)
check("1. text and file capabilities", s.nl("tra_loi_tu_javis") and channels.can_send_file("pancake") and s.nl("bot"))
check("1. the webhook address is offered (optional)", ui.get("webhook") == "/ext/pancake-inbox/webhook", ui.get("webhook"))
check("1. comment threads are declared", m.COMMENT_CHAT_PREFIX == "cmt:")

# ---- 2. networks ---------------------------------------------------------------------------------------------------
cases = {"spo_1": "shopee", "tts_9": "tiktok_shop", "tt_9": "tiktok", "ttm_9": "tiktok", "lzd_1": "lazada",
         "123456": "facebook", "igo_5": "instagram", "pzl_1": "zalo", "zl_1": "zalo", "ln_1": "line", "abc_1": ""}
got = {k: m.network_of_page(k) for k in cases}
check("2. page id prefix -> network", got == cases, got)

# ---- 3. plugin route -----------------------------------------------------------------------------------------------
c = TestClient(main.app, base_url="http://127.0.0.1:8080")
r = c.post("/ext/pancake-inbox/check", data={"page_id": SHOP, "page_access_token": TOKENS[SHOP]})
j = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
check("3. check route answers one Shopee option", r.status_code == 200 and j.get("pages") == [
    {"id": SHOP, "name": "Shopee · " + SHOP, "network": "shopee"}], r.text)
r = c.post("/ext/pancake-inbox/check", data={"page_id": SHOP, "page_access_token": "wrong-SECRET-tok"})
check("3. a refused token is a 400 that never echoes the token",
      r.status_code == 400 and r.json().get("ok") is False and "wrong-SECRET-tok" not in r.text, r.text)

# ---- 4. accounts through the real routes ---------------------------------------------------------------------------
tok = json.dumps({"page_id": SHOP, "page_access_token": TOKENS[SHOP]})
r = c.post("/channels/accounts", data={"channel": "pancake", "token": tok, "label": "Shop Shopee"})
j = r.json()
check("4. Shopee page account created", r.status_code == 200 and j.get("ok"), r.text)
acc_id = j.get("id", "")
acc = j.get("account") or {}
check("4. public meta shows the network", (acc.get("meta") or {}).get("network") == "shopee", acc.get("meta"))
check("4. the stored token is the page's JSON", m.split_credentials(channel_accounts.get_token(acc_id))
      == {"page_id": SHOP, "page_access_token": TOKENS[SHOP]})
r = c.post(f"/channels/accounts/{acc_id}/update",
           data={"token": json.dumps({"page_id": "spo_other", "page_access_token": "x"})})
check("4. an edit cannot repoint the account to another page",
      r.status_code == 400 and r.json().get("code") == "provider_identity_changed", r.text)
r = c.post("/channels/accounts", data={"channel": "pancake", "token": json.dumps({"page_id": SHOP}), "label": "x"})
check("4. a missing token is refused before Pancake is called", r.status_code == 400
      and r.json().get("code") == "missing_fields", r.text)
fb = json.dumps({"page_id": FB, "page_access_token": TOKENS[FB]})
r = c.post("/channels/accounts", data={"channel": "pancake", "token": fb, "label": "FB"})
check("4. a Facebook page needs the duplicate acknowledgement (Messenger answers Facebook)",
      r.status_code == 400 and r.json().get("code") == "network_covered_by_core", r.text)
r = c.post("/channels/accounts", data={"channel": "pancake", "token": fb, "label": "FB", "dup_ack": "facebook"})
check("4. with the acknowledgement it is created", r.status_code == 200 and r.json().get("ok"), r.text)
r = c.post(f"/channels/accounts/{acc_id}/update", data={"settings": json.dumps({"poll_seconds": 2})})
check("4. poll interval below the floor is refused", r.status_code == 400, r.text)
r = c.post(f"/channels/accounts/{acc_id}/update", data={"settings": json.dumps({"poll_seconds": 30})})
check("4. poll interval saved", r.status_code == 200
      and (channel_accounts.get_account(acc_id).get("meta") or {}).get("poll_seconds") == 30, r.text)


# ---- 5. the poller -------------------------------------------------------------------------------------------------
async def scenario():
    import httpx
    answers, events = [], []

    async def answer(text, meta, progress):
        answers.append((text, dict(meta)))
        return {"text": "Dạ em chào chị, shop còn hàng ạ", "files": []}

    async def event(kind, payload):
        events.append((kind, dict(payload)))

    dl = Path(STATE) / "downloads"

    def bot():
        b = m.PancakeBot(tok, "", answer, precheck_fn=None, event_fn=event, giau_trang_thai=True,
                         account_id=acc_id, download_dir=lambda chat: dl)
        return b

    async def settle(b):
        for _ in range(50):
            live = [t for t in b._current.values() if t and not t.done()]
            if not live:
                return
            await asyncio.gather(*live, return_exceptions=True)

    add_msg(SHOP, "c1", {"id": "cus-1", "name": "Chị Hoa"}, "Hôm qua em hỏi rồi")
    b = bot()
    async with httpx.AsyncClient() as cl:
        n = await b.poll_once(cl)
        check("5. first look is history: nothing answered", n == 0 and not answers, answers)
        add_msg(SHOP, "c1", {"id": "cus-1", "name": "Chị Hoa"}, "Áo size M còn không shop?")
        DB["convs"][SHOP]["c1"]["tags"] = [None, {"id": 33, "text": " BOT trực "}, {}, {"text": "VIP"}]
        n = await b.poll_once(cl)
        await settle(b)
        check("5. a new customer message is answered once", n == 1 and len(answers) == 1
              and answers[0][0] == "Áo size M còn không shop?", answers)
        meta = answers[0][1] if answers else {}
        check("5. labels by name, null tags skipped", meta.get("labels") == ["BOT trực", "VIP"], meta)
        check("5. the turn carries chat, customer and network", meta.get("chat_id") == "c1"
              and meta.get("network") == "shopee" and meta.get("user_name") == "Chị Hoa"
              and meta.get("chat_type") == "private", meta)
        sent = DB.get("sent") or []
        check("5. the reply went to Pancake as reply_inbox", sent and sent[-1][2] == {
            "action": "reply_inbox", "message": "Dạ em chào chị, shop còn hàng ạ"}, sent)
        n = await b.poll_once(cl)
        check("5. Javis's own reply is not answered nor taken for staff", n == 0 and len(answers) == 1 and not events,
              (answers, events))
        add_msg(SHOP, "c1", {"id": "cus-1", "name": "Chị Hoa"}, "Dạ em chào chị, shop còn hàng ạ")
        await b.poll_once(cl)
        await settle(b)
        check("5. a customer who repeats the bot's words is still heard", len(answers) == 2
              and answers[-1][0] == "Dạ em chào chị, shop còn hàng ạ", answers[-1:])
        answers.pop()
        add_msg(SHOP, "c1", {"id": SHOP, "admin_id": "a1", "admin_name": "Lan"}, "Chị chờ em check kho nhé")
        await b.poll_once(cl)
        check("5. a staff reply goes to the inbox as staff, not answered", len(answers) == 1 and events
              and events[-1][0] == "staff_sent" and events[-1][1].get("text") == "Chị chờ em check kho nhé"
              and events[-1][1].get("account_id") == acc_id, events)
        check("5. the customer's turn carries Pancake's time as received_at",
              meta.get("received_at") == m._ts(DB["msgs"][(SHOP, "c1")][1]["inserted_at"]), meta.get("received_at"))
        add_msg(SHOP, "c1", {"id": SHOP, "is_automated": True}, "Cảm ơn bạn đã nhắn tin cho shop!")
        add_msg(SHOP, "c1", {"id": SHOP}, "", attachments=[{"type": "system_message", "url": ""}])
        k = len(events)
        await b.poll_once(cl)
        check("5. only the greeting is kept as automatic context",
              len(answers) == 1 and [e[0] for e in events[k:]] == ["automatic_sent"], events[k:])
        add_msg(SHOP, "c1", {"id": SHOP, "admin_name": " Public API "}, "From another bot")
        add_msg(SHOP, "c1", {"id": SHOP, "admin_name": "Lan"}, "Ad", attachments=[{"type": "ad_click"}])
        add_msg(SHOP, "c1", {"id": "cus-1"}, "", attachments=[{"type": "come_from_tiktok_ads"}])
        add_msg(SHOP, "c1", {"id": "cus-1"}, "Tiktok Ads")
        DB["msgs"][(SHOP, "c1")][-1]["id"] = "ttads_231"
        add_msg(SHOP, "c1", {"id": SHOP, "admin_name": "Public API"}, "Dạ em chào chị, shop còn hàng ạ")
        k = len(events)
        await b.poll_once(cl)
        check("5. ad cards and Public API are automatic, a changed-id echo is not recorded twice",
              len(answers) == 1 and [e[0] for e in events[k:]] == ["automatic_sent"] * 4, events[k:])
        k = len(events)
        ad_at = CLOCK[0] - 5
        tick(120)
        add_msg(SHOP, "c1", {"id": SHOP}, "Greeting", at=ad_at)
        await b.poll_once(cl)
        check("5. a greeting delivered two minutes after its ad uses the source time",
              [e[0] for e in events[k:]] == ["automatic_sent"], events[k:])
        k = len(events)
        # Issue #2448: a reply typed in the marketplace's seller app comes back as the page, with no staff name.
        add_msg(SHOP, "c1", {"id": SHOP, "name": "Shop Demo"}, "Dạ shop gửi chị bảng size nhé")
        add_msg(SHOP, "c1", {"id": SHOP, "name": "Shop Demo"}, "",
                attachments=[{"type": "photo", "url": BASE + "/img.jpg"}])
        await b.poll_once(cl)
        new = events[k:]
        check("5. a seller-app reply (the page, no staff name) goes to the inbox as staff", len(answers) == 1
              and [e[0] for e in new] == ["staff_sent", "staff_sent"]
              and new[0][1].get("text") == "Dạ shop gửi chị bảng size nhé", new)
        fl = (new[1][1].get("files") if len(new) > 1 else None) or []
        check("5. a picture the staff sent is downloaded into the event's files", len(fl) == 1
              and fl[0]["kind"] == "image" and fl[0]["name"] == "img.jpg" and Path(fl[0]["path"]).is_file(), new[1:])
        k = len(events)
        r = c.post(f"/channels/accounts/{acc_id}/update", data={"settings": json.dumps({"unnamed_page": "automatic"})})
        add_msg(SHOP, "c1", {"id": SHOP}, "Another greeting")
        add_msg(SHOP, "c1", {"id": SHOP, "admin_name": "Lan"}, "Staff")
        await b.poll_once(cl)
        check("5. opt-in ignores only anonymous page messages for handoff", r.status_code == 200
              and [e[0] for e in events[k:]] == ["automatic_sent", "staff_sent"], events[k:])
        c.post(f"/channels/accounts/{acc_id}/update", data={"settings": json.dumps({"unnamed_page": "detect"})})
        # A message that reaches Pancake late, with a time before what was already read, is still read once.
        mark = b._state["marks"]["c1"][1]
        add_msg(SHOP, "c1", {"id": SHOP, "admin_id": "a1", "admin_name": "Lan"}, "Tin về trễ", at=int(mark) - 20)
        k = len(events)
        await b.poll_once(cl)
        check("5. a message synced in late (older than the mark) is not lost", [e[1].get("text") for e in events[k:]]
              == ["Tin về trễ"], events[k:] or "no event")
        add_msg(SHOP, "c1", {"id": "cus-1", "name": "Chị Hoa"}, "Ok")
        k = len(events)
        await b.poll_once(cl)
        await settle(b)
        check("5. ...and only once", len(events) == k and answers[-1][0] == "Ok", events[k:])
        answers.pop()
        add_msg(SHOP, "c1", {"id": SHOP, "admin_id": "a1", "admin_name": "Lan"}, "Lịch sử",
                at=int(b._state["baseline_msg"]) - 10)
        b._state["marks"]["c1"][1] = b._state["baseline_msg"] + 60     # the window now reaches past the first look
        k = len(events)
        await b.poll_once(cl)
        check("5. the late window never reaches before the first look", len(events) == k, events[k:])
        # A file Javis sent whose id comes back different is still Javis's, once.
        m._remember_sent_file(SHOP, "c1", "id-pancake-never-shows")
        add_msg(SHOP, "c1", {"id": SHOP, "uid": "u-owner", "admin_name": "Owner"}, "",
                attachments=[{"type": "photo", "url": BASE + "/img.jpg"}])
        add_msg(SHOP, "c1", {"id": SHOP, "admin_id": "a1", "admin_name": "Lan"}, "",
                attachments=[{"type": "photo", "url": BASE + "/img.jpg"}])
        k = len(events)
        await b.poll_once(cl)
        check("5. Javis's own file is not staff, a staff file right after it is", len(events) == k + 1
              and len(events[-1][1].get("files") or []) == 1, events[k:])
        add_msg(SHOP, "c2", {"id": "cus-2", "name": "Anh Minh"}, "",
                attachments=[{"type": "photo", "url": BASE + "/img.jpg"}], customer=("cus-2", "Anh Minh"))
        await b.poll_once(cl)
        await settle(b)
        last = answers[-1][0] if answers else ""
        check("5. a photo is downloaded and described", len(answers) == 2 and str(dl) in last
              and last.endswith(".jpg]"), last)
        b.stop()
        b2 = bot()
        n = await b2.poll_once(cl)
        check("5. a restart answers nothing again", n == 0 and len(answers) == 2)
        add_msg(SHOP, "c1", {"id": "cus-1", "name": "Chị Hoa"}, "Ship về Đà Nẵng mấy ngày?")
        n = await b2.poll_once(cl)
        await settle(b2)
        check("5. ...and does not miss the next message", n == 1 and answers[-1][0] == "Ship về Đà Nẵng mấy ngày?",
              answers[-1:])
        b2.stop()

    # ---- 6. inbox replies, file, bad token
    tk = {"id": acc_id, "token": tok}
    ok, err = await m.gui(tk, "c2", "**Dạ** anh gửi giúp em mã đơn")
    check("6. gui sends plain text from the inbox", ok and DB["sent"][-1][2].get("message") == "Dạ anh gửi giúp em mã đơn",
          (ok, err, DB["sent"][-1:]))
    img = Path(STATE) / "sp.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
    ok, err = await m.send_file(tk, "c2", str(img), "Mẫu này ạ")
    check("6. send_file uploads then sends the content id", ok and DB["uploads"] == 1
          and DB["sent"][-1][2] == {"action": "reply_inbox", "content_ids": ["content-1"]}
          and DB["sent"][-2][2].get("message") == "Mẫu này ạ", (ok, err, DB["sent"][-2:]))
    bad = m.PancakeBot(json.dumps({"page_id": SHOP, "page_access_token": "nope-SECRET"}), "", answer,
                       giau_trang_thai=True, account_id=acc_id)
    bad.start()
    for _ in range(40):
        await asyncio.sleep(0.05)
        if bad.status == "error":
            break
    check("6. a token Pancake refuses puts the bot in error, token not shown",
          bad.status == "error" and bad.last_error and "nope-SECRET" not in bad.last_error, (bad.status, bad.last_error))
    bad.stop()


asyncio.run(scenario())


# ---- 7. end to end through the core runtime: a bot started by `start_bot`, the inbox store, the network field --------
async def end_to_end():
    import chatbot_runtime
    import chatbot_store
    import conversations
    turns = []

    async def fake_answer(text, meta, progress=None, **kw):
        turns.append((text, dict(meta or {})))
        return {"text": "Dạ size M còn ạ", "files": []}

    brain = Path(STATE) / "brain-e2e"
    (brain / "agents").mkdir(parents=True, exist_ok=True)
    (brain / "agents" / "ban-hang.md").write_text("---\nname: Bán hàng\n---\nTrả lời khách lịch sự.", encoding="utf-8")
    chatbot_runtime.wire(answer=fake_answer, brain_root=lambda b=None: brain,
                         read_agent=lambda b, slug: ({"name": "Bán hàng"}, "Trả lời khách lịch sự."))
    bid, err = chatbot_store.create_bot({"name": "Bot Shopee", "agent_slug": "ban-hang", "brain": "brain-e2e",
                                         "channel": "pancake", "account_ids": [acc_id], "reply_when": "always"})
    check("7. a bot is created on the Pancake account", bool(bid), err)
    if not bid:
        return
    # Poll every 5 seconds (the floor) so the test is short.
    channel_accounts.update_account(acc_id, {"meta": {**(channel_accounts.get_account(acc_id).get("meta") or {}),
                                                     "poll_seconds": 5}})
    ok, why = chatbot_runtime.start_bot(bid)
    check("7. start_bot starts the Pancake transport", ok, why)
    run = chatbot_runtime._RUNNING.get(bid) or {}
    tb = (run.get("pollers") or {}).get(acc_id)
    check("7. the runtime built a PancakeBot for the account", type(tb).__name__ == "PancakeBot", type(tb))
    for _ in range(40):                       # the first look (history) happens at once
        await asyncio.sleep(0.1)
        if tb and tb._state and tb._state.get("baseline") is not None:
            break
    n0 = len(DB.get("sent") or [])
    add_msg(SHOP, "c9", {"id": "cus-9", "name": "Chị Lan"}, "Cho chị hỏi giá áo này", customer=("cus-9", "Chị Lan"))
    for _ in range(150):
        await asyncio.sleep(0.1)
        if len(DB.get("sent") or []) > n0:
            break
    sent = (DB.get("sent") or [])[n0:]
    check("7. the bot answered through Pancake", sent and sent[0][1] == "c9"
          and sent[0][2].get("message") == "Dạ size M còn ạ", sent)
    check("7. the bot's turn saw the customer's words", any("Cho chị hỏi giá áo này" in t[0] for t in turns), turns)
    db = conversations._conn()
    rows = [tuple(r) for r in db.execute("SELECT external_chat_id, network, last_message FROM conversations")]
    row = next((r for r in rows if r[0] == "c9"), None)
    check("7. the inbox recorded the chat with its network", row is not None and row[1] == "shopee", rows)
    chatbot_runtime.stop_bot(bid)


asyncio.run(end_to_end())
# ---- 8. network logos: every declared logo survives the core's SVG filter ----------------------------------------
check("8. the channel declares its networks' logos", {"shopee", "lazada", "tiktok_shop", "line"} <= set(m.NETWORK_LOGOS)
      and "_doc" not in m.NETWORK_LOGOS, sorted(m.NETWORK_LOGOS))
bad = [k for k, v in m.NETWORK_LOGOS.items() if v.get("logo_svg") and not channels._clean_svg(v["logo_svg"])]
check("8. no logo is refused by the core's SVG filter", not bad, bad)
check("8. every logo stays under the core's size cap", all(len(v.get("logo_svg") or "") <= 8000
                                                          for v in m.NETWORK_LOGOS.values()))
if hasattr(channels, "_network_logos"):        # a Javis that reads NETWORK_LOGOS (javis-os#1999)
    nl = {n["id"]: n for n in ({k["id"]: k for k in channels.cho_giao_dien()}.get("pancake") or {}).get("network_logos")}
    check("8. the inbox gets Shopee with its logo and TikTok Shop by name", nl.get("shopee", {}).get("logo_svg")
          and nl.get("tiktok_shop", {}).get("nhan") == "TikTok Shop" and nl.get("tokopedia", {}).get("logo_svg") == "",
          sorted(nl))
async def group_scenario():
    import httpx
    page = "pzl_100"
    TOKENS[page] = "zalo-test"
    token = json.dumps({"page_id": page, "page_access_token": TOKENS[page]})
    verified = await m.verify_token(token)
    check("group capability for personal Zalo pages", verified.get("vao_duoc_nhom") and ui.get("co_nhom"), verified)
    check("group signals in either API response",
          m._is_group("other", {"from": {"is_group": True}}, {})
          and m._is_group("other", {}, {"customers": [{"is_group_customer": True}]}))
    calls = []
    events = []

    async def answer(text, meta, progress):
        calls.append((text, meta))
        return {"text": "", "files": []}

    async def event(kind, payload):
        events.append((kind, payload))

    b = m.PancakeBot(token, "", answer, event_fn=event, account_id=acc_id)
    chat = "pzl_g_123"
    async with httpx.AsyncClient() as cl:
        add_msg(page, chat, {"id": "u"}, "old")
        await b.poll_once(cl)
        for uid, name in (("pzl_u_1", "staff"), ("pzl_u_2", "Bình"), ("pzl_u_3", "Lan")):
            add_msg(page, chat, {"id": uid, "uid": uid, "name": name}, "Hello", customer=(chat, "Group A"))
        await b.poll_once(cl)
        await asyncio.gather(*list(b._current.values()))
        check("group identity and actual customer are distinct", len(calls) == 1
              and calls[0][1]["chat_type"] == "group" and calls[0][1]["chat_title"] == "Group A"
              and calls[0][1]["user_id"] == "pzl_u_3" and calls[0][1]["user_name"] == "Lan", calls)
        check("group discovered, configured uid and name are confirmed staff",
              [e[0] for e in events] == ["thay_nhom", "staff_sent", "staff_sent"]
              and all(e[1]["confirmed_staff"] and e[1]["chat_type"] == "group" for e in events[1:]), events)
    b.stop()


r = c.post(f"/channels/accounts/{acc_id}/update", data={"settings": json.dumps({"group_staff": "pzl_u_1, BÌNH"})})
check("group staff saved on the account", r.status_code == 200, r.text)
asyncio.run(group_scenario())
ok, why = m.clean_settings({"poll_seconds": "15"})
check("6. clean_settings keeps a valid number", ok == {"poll_seconds": 15} and not why, (ok, why))
check("6. settings spec: poll interval and comment mode",
      [x["key"] for x in m.account_settings_spec()] == ["poll_seconds", "comments", "unnamed_page", "group_staff"]
      and [o["value"] for o in m.account_settings_spec()[1]["options"]] == ["inbox", "reply", "off"])
ok, why = m.clean_settings({"poll_seconds": "15", "comments": "reply"})
check("6. clean_settings keeps a comment mode", ok == {"poll_seconds": 15, "comments": "reply"}, (ok, why))
ok, why = m.clean_settings({"comments": "spam"})
check("6. an unknown comment mode is refused", ok is None and why, (ok, why))
ok, why = m.clean_settings({"comments": ""})
check("6. an empty comment mode (an older Javis's number box) keeps what is stored", ok == {}, (ok, why))
check("6. tokens never leave through redaction", "SECRET" not in m._redact("x?page_access_token=tok-SECRET&y=1"))


# ---- 9. comments ------------------------------------------------------------------------------------------------------
async def comments():
    import httpx
    answers = []

    async def answer(text, meta, progress):
        answers.append((text, dict(meta)))
        return {"text": "Dạ áo còn đủ size ạ, anh nhắn shop để em tư vấn nhé", "files": []}

    def set_mode(mode):
        r = c.post(f"/channels/accounts/{acc_id}/update", data={"settings": json.dumps({"comments": mode})})
        return r.status_code == 200 and (channel_accounts.get_account(acc_id).get("meta") or {}).get("comments") == mode

    async def settle(b):
        for _ in range(50):
            live = [t for t in b._current.values() if t and not t.done()]
            if not live:
                return
            await asyncio.gather(*live, return_exceptions=True)

    check("9. comment mode saved through the account form", set_mode("off"))
    check("9. a missing mode reads as the default", m.comment_mode("no-such-account") == "inbox")
    post = SHOP + "_post1"
    thread = "post1_c100"
    add_comment(SHOP, thread, {"id": "cus-7", "name": "Anh Tuấn"}, "Áo này giá sao shop? (cũ)", post)
    b = m.PancakeBot(tok, "", answer, giau_trang_thai=True, account_id=acc_id)
    async with httpx.AsyncClient() as cl:
        await b.poll_once(cl)
        check("9. comments off: the list asks private chats only", DB["list_types"][-1] == "INBOX", DB["list_types"][-3:])
        check("9. set to reply", set_mode("reply"))
        n = await b.poll_once(cl)
        check("9. comments switched on: the list asks every kind", DB["list_types"][-1] == "", DB["list_types"][-3:])
        check("9. old comments are history, nothing answered", n == 0 and not answers, answers)
        cm = add_comment(SHOP, thread, {"id": "cus-8", "name": "Chị Mai"}, "Size L còn không ạ?", post,
                         customer=("cus-7", "Anh Tuấn"), parent="cm-root")
        n = await b.poll_once(cl)
        await settle(b)
        check("9. a new comment is handed on once", n == 1 and len(answers) == 1, answers)
        meta = answers[0][1] if answers else {}
        check("9. as a cmt: thread, named after its writer", meta.get("chat_id") == "cmt:" + thread
              and meta.get("user_name") == "Chị Mai" and meta.get("comment") is True and meta.get("comment_id") == cm,
              meta)
        check("9. with the post card kept on the conversation", (meta.get("conversation_metadata") or {}).get("post") == {
            "id": post, "text": "Áo thun cotton mới về, đủ size", "image": "https://content.pancake.vn/a.jpg"}, meta)
        check("9. and the public-comment note for the model", "PUBLIC comment" in str(meta.get("ghi_chu_dau"))
              and "Áo thun cotton" in str(meta.get("ghi_chu_dau")), meta.get("ghi_chu_dau"))
        sent = DB["sent"][-1]
        check("9. the bot answered under that comment", sent[1] == thread and sent[2].get("action") == "reply_comment"
              and sent[2].get("message_id") == cm and "đủ size" in sent[2].get("message", ""), sent)
        n = await b.poll_once(cl)
        check("9. its own reply is not read back", n == 0 and len(answers) == 1, answers[-1:])
        add_comment(SHOP, thread, {"id": SHOP, "admin_id": "a1", "admin_name": "Lan"}, "Dạ còn ạ", post)
        events = []

        async def ev(kind, payload):
            events.append((kind, payload))
        b.event_fn = ev
        await b.poll_once(cl)
        check("9. a staff reply under the comment goes to the inbox as staff", events
              and events[-1][1].get("chat_id") == "cmt:" + thread and len(answers) == 1, events)
        check("9. set to inbox", set_mode("inbox"))
        add_comment(SHOP, thread, {"id": "cus-9", "name": "Anh Phát"}, "Ship tỉnh không shop", post)
        await b.poll_once(cl)
        check("9. inbox mode records the comment without a bot turn", answers[-1][1].get("log_only") is True
              and answers[-1][0] == "Ship tỉnh không shop", answers[-1:])
        k = len(DB["sent"])
        await settle(b)
        check("9. ...and sends nothing", len(DB["sent"]) == k)
        check("9. set to off", set_mode("off"))
        add_comment(SHOP, thread, {"id": "cus-9", "name": "Anh Phát"}, "Alo shop", post)
        n_before = len(answers)
        await b.poll_once(cl)
        check("9. off: comments are not read", len(answers) == n_before)
        b.stop()
    # The owner's replies from the inbox.
    tk = {"id": acc_id, "token": tok}
    ok, err = await m.gui(tk, "cmt:" + thread, "Dạ shop ship toàn quốc ạ", reply_comment={"id": cm, "name": "Chị Mai"})
    check("9. the owner's Reply goes under the comment named", ok and DB["sent"][-1][2] == {
        "action": "reply_comment", "message_id": cm, "message": "Dạ shop ship toàn quốc ạ"}, (ok, err, DB["sent"][-1:]))
    ok, err = await m.gui(tk, "cmt:" + thread, "Cảm ơn mọi người")
    newest = [x for x in DB["msgs"][(SHOP, thread)] if x["from"]["id"] not in (SHOP,)][-1]["id"]
    check("9. without a target it goes under the newest customer comment", ok
          and DB["sent"][-1][2].get("message_id") == newest, (ok, err, DB["sent"][-1:], newest))
    img = Path(STATE) / "cm.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
    ok, err = await m.send_file(tk, "cmt:" + thread, str(img), "")
    check("9. an image under a comment needs words", not ok and err, (ok, err))
    ok, err = await m.send_file(tk, "cmt:" + thread, str(img), "Mẫu đây ạ")
    check("9. an image with words is ONE reply under the comment", ok and DB["sent"][-1][2].get("action") == "reply_comment"
          and DB["sent"][-1][2].get("message") == "Mẫu đây ạ" and DB["sent"][-1][2].get("content_ids"),
          (ok, err, DB["sent"][-1:]))
    long = "Dạ " + "rất " * 600
    ok, err = await m.gui(tk, "cmt:" + thread, long)
    check("9. a long answer is ONE cut reply under the comment", ok and len(DB["sent"][-1][2]["message"]) <= m.MAX_COMMENT
          and DB["sent"][-1][2]["message"].endswith("…"), len(DB["sent"][-1][2].get("message", "")))


asyncio.run(comments())

# ---- 10. webhook and the pasted page link --------------------------------------------------------------------------
info = asyncio.run(m.webhook_info("http://127.0.0.1:8080", {}))
secret = m.webhook_secret()
check("10. the form gets one address with the secret, optional", info.get("webhook_url")
      == f"http://127.0.0.1:8080/ext/pancake-inbox/webhook?k={secret}" and info.get("https_optional") is True
      and info.get("https") is False and info.get("warning"), info)
check("10. the secret is long and stays the same", len(secret) >= 32 and m.webhook_secret() == secret)
r = c.get("/channels/webhook-info?channel=pancake&config_only=1")
check("10. the core route serves it to the form", r.status_code == 200 and r.json().get("https_optional") is True
      and secret in r.json().get("webhook_url", ""), r.text)
nc = TestClient(main.app, base_url="http://127.0.0.1:8080")    # no cookie: what Pancake's server is
r = nc.post("/ext/pancake-inbox/webhook?k=wrong", json={"page_id": SHOP, "event_type": "messaging"})
check("10. a wrong secret is refused", r.status_code == 403, (r.status_code, r.text))
r = nc.get(f"/ext/pancake-inbox/webhook?k={secret}")
check("10. Pancake's Verify (GET) gets 200 with the right secret", r.status_code == 200, (r.status_code, r.text))
r = nc.post(f"/ext/pancake-inbox/webhook?k={secret}", content=b"not json")
check("10. a body that is not JSON still answers 200 (no suspension)", r.status_code == 200, (r.status_code, r.text))


async def webhook_wake():
    answers = []

    async def answer(text, meta, progress):
        answers.append(text)
        return {"text": "Dạ em đây ạ", "files": []}

    channel_accounts.update_account(acc_id, {"meta": {**(channel_accounts.get_account(acc_id).get("meta") or {}),
                                                     "poll_seconds": 120}})
    b = m.PancakeBot(tok, "", answer, giau_trang_thai=True, account_id=acc_id)
    b.start()
    for _ in range(50):
        await asyncio.sleep(0.1)
        if b._state and b._state.get("baseline") is not None and b._wake is not None:
            break
    add_msg(SHOP, "c-wh", {"id": "cus-w", "name": "Chị Hà"}, "Shop ơi còn hàng không", customer=("cus-w", "Chị Hà"))
    await asyncio.sleep(0.5)
    check("10. with a 2-minute interval nothing is read yet", not answers, answers)
    st, ans = m.on_webhook(secret, {"page_id": SHOP, "event_type": "messaging",
                                    "data": {"message": {"message": "FORGED TEXT"}}})
    check("10. the right secret wakes the page's poller", st == 200 and ans.get("woken") == 1, (st, ans))
    for _ in range(60):
        await asyncio.sleep(0.1)
        if answers:
            break
    check("10. ...which reads the message from the API at once", answers == ["Shop ơi còn hàng không"], answers)
    check("10. nothing from the webhook body is used", "FORGED TEXT" not in " ".join(answers))
    check("10. while webhooks come, the poller looks by itself every 2 minutes at most",
          b.webhook_live() and b._pace() >= m.WEBHOOK_FALLBACK_S, b._pace())
    st, ans = m.on_webhook(secret, {"page_id": "spo_unknown", "event_type": "messaging"})
    check("10. an unknown page wakes nothing and still answers 200", st == 200 and ans.get("woken") == 0, (st, ans))
    b.stop()
    check("10. a stopped bot is no longer woken", m.on_webhook(secret, {"page_id": SHOP})[1].get("woken") == 0)
    channel_accounts.update_account(acc_id, {"meta": {**(channel_accounts.get_account(acc_id).get("meta") or {}),
                                                     "poll_seconds": 10}})


asyncio.run(webhook_wake())
links = {"https://pages.fm/spo_778899/conversations?c=1": "spo_778899", "pages.fm/1029384756": "1029384756",
         "  tts_55  ": "tts_55", "https://www.pages.fm/ttm_9": "ttm_9"}
got = {k: m.clean_page_id(k) for k in links}
check("10. a pasted pages.fm link gives the Page ID", got == links, got)
r = c.post("/ext/pancake-inbox/check", data={"page_id": "https://pages.fm/" + SHOP + "/settings",
                                             "page_access_token": TOKENS[SHOP]})
check("10. Check page takes the link too", r.status_code == 200 and r.json().get("pages", [{}])[0].get("id") == SHOP,
      r.text)

srv.shutdown()
print()
print("FAILED: " + ", ".join(fails) if fails else "all ok")
raise SystemExit(1 if fails else 0)
