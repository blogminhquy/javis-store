"""The Zernio inbox channel of javis.zernio (channels/zernio.py + plugins/zernio-inbox), on a real Javis OS.

    JAVIS_OS_DIR=../javis-os python tests/javis.zernio/test_zernio_channel.py

No network: a fake Zernio API on 127.0.0.1 stands in for zernio.com (JAVIS_ZERNIO_API, loopback only). The pack is
copied into a temporary state dir and consented like the installer does, then checked through Javis's own routes and
the transport itself:
1. The channel loads from the pack, with its logo and its declared form (API key + account select with network).
2. The plugin lists only accounts with direct messages, X named "x", and never echoes the key on a refusal.
3. Accounts through POST /channels/accounts: a TikTok account, a WeChat one needs the duplicate acknowledgement
   (WeChat has a core channel), an edit with an empty key keeps the saved key, an edit cannot repoint.
4. The poller over the change feed: history is not answered, a new message is answered once and as one message,
   Javis's own API send is ignored, a person on the shop's side (Zernio inbox or the phone) makes the bot step aside,
   broadcasts and standby messages are ignored, a chat the feed returns again unchanged is not read again, a burst of
   20 chats is read over two looks without loss, and a restart neither answers again nor misses the next message.
5. Replying from the inbox (gui, send_file multipart), a revoked key stops the poller with a clear error.
8. Bot switched off: the account keeps filing DMs into the inbox with no AI (needs a Javis OS with
   `chatbot_runtime.start_filing`); with the bot limited to chosen people, a stranger's DM is filed, not answered.
7. Reusing the Zernio connection of the Connections page: the form lists it (never its key), loads accounts through
   it, an account stores the connection id and not the key, a key changed on the Connections page carries over, and a
   removed connection stops the channel with a clear message instead of a key error.
"""
import asyncio
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

STORE = Path(__file__).resolve().parents[2]
PACK = STORE / "packs" / "javis.zernio"
ROOT = Path(os.environ.get("JAVIS_OS_DIR") or (STORE.parent / "javis-os")).resolve()
SERVER = ROOT / "server"
if not (SERVER / "channels" / "__init__.py").is_file():
    raise SystemExit(f"Javis OS checkout not found at {ROOT} (set JAVIS_OS_DIR)")
sys.path.insert(0, str(SERVER))

STATE = tempfile.mkdtemp(prefix="javis-zernio-channel-")
os.environ["JAVIS_STATE_DIR"] = STATE

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (("  [" + str(extra)[:500] + "]") if extra and not cond else ""))
    if not cond:
        fails.append(name)


# ---- Fake Zernio ----------------------------------------------------------------------------------------------------
KEY = "sk_live_SECRETKEY"
TT, WC = "acc_tiktok_1", "acc_wechat_1"
ACCOUNTS = [
    {"_id": TT, "platform": "tiktok", "username": "shopnho", "isActive": True},
    {"_id": WC, "platform": "wechat", "username": "shopcn", "isActive": True},
    {"_id": "acc_x_1", "platform": "twitter", "username": "shopx", "isActive": True, "needsReconnection": True},
    {"_id": "acc_yt_1", "platform": "youtube", "username": "shopyt", "isActive": True},     # no DMs: not offered
]
DB = {"convs": {}, "msgs": {}, "n": 0, "sent": [], "calls": []}
T = [time.time()]


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def add_msg(acc, conv, direction, text="", via=None, name="Mai", standby=False, attachments=None):
    T[0] = max(T[0] + 0.01, time.time() + 0.01)
    DB["n"] += 1
    mid = f"pm{DB['n']}"
    m = {"id": mid, "conversationId": conv, "accountId": acc, "platform": "tiktok", "message": text,
         "senderId": "u-" + conv if direction == "incoming" else acc, "senderName": name if direction == "incoming"
         else "shop", "direction": direction, "createdAt": iso(T[0]), "attachments": attachments or [],
         "sentVia": via, "metadata": {"standby": True} if standby else {}}
    DB["msgs"].setdefault(conv, []).append(m)
    DB["convs"][conv] = {"id": conv, "platform": "tiktok", "accountId": acc, "participantId": "u-" + conv,
                         "participantName": name, "updatedAt": iso(T[0]), "status": "active"}
    return mid


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, code, obj, headers=None):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _route(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        DB["calls"].append((self.command, u.path, q))
        if self.headers.get("Authorization") != f"Bearer {KEY}":
            return self._json(401, {"error": {"code": "unauthorized", "message": "Invalid API key " + KEY[:4]}})
        p = u.path
        if p == "/api/v1/accounts":
            plats = set((q.get("platforms") or "").split(","))
            return self._json(200, {"accounts": [a for a in ACCOUNTS if a["platform"] in plats]})
        if p == "/api/v1/inbox/conversations":
            since = q.get("updatedSince") or ""
            rows = sorted([c for c in DB["convs"].values() if c["accountId"] == q.get("accountId")
                           and c["updatedAt"] >= since], key=lambda c: c["updatedAt"])
            return self._json(200, {"data": rows, "pagination": {"hasMore": False, "nextCursor": None},
                                    "sync": {"nextUpdatedSince": iso(time.time() - 60)}})
        parts = p.strip("/").split("/")
        if parts[:4] == ["api", "v1", "inbox", "conversations"] and len(parts) == 6 and parts[5] == "messages":
            conv = parts[4]
            if self.command == "GET":
                ms = sorted(DB["msgs"].get(conv, []), key=lambda m: m["createdAt"], reverse=True)
                return self._json(200, {"status": "success", "messages": ms[: int(q.get("limit") or 100)],
                                        "pagination": {"hasMore": False, "nextCursor": None}})
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n)
            ctype = self.headers.get("Content-Type") or ""
            if ctype.startswith("application/json"):
                body = json.loads(raw or b"{}")
            else:
                body = {"multipart": True, "has_attachment": b'name="attachment"' in raw,
                        "message": "Mẫu này ạ" if "Mẫu này ạ".encode() in raw else ""}
            DB["sent"].append((conv, body))
            mid = add_msg(body.get("accountId") or TT, conv, "outgoing", body.get("message") or "", via="api")
            return self._json(200, {"success": True, "data": {"messageId": mid}})
        return self._json(404, {"error": "not found"})

    do_GET = _route
    do_POST = _route


srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_address[1]}"
os.environ["JAVIS_ZERNIO_API"] = BASE + "/api/v1"

import main  # noqa: E402
import packs  # noqa: E402
import channels  # noqa: E402
import channel_accounts  # noqa: E402
from plugins_host import _digest_thu_muc  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

dest = Path(STATE) / "packs" / "javis.zernio"
shutil.copytree(PACK, dest)
packs.LEDGER.write_text(json.dumps({"javis.zernio": {"enabled": True, "code_digest": _digest_thu_muc(dest)}}))
packs.invalidate()
channels.reload_registry()

s = channels.spec("zernio")
check("1. pack channel loaded", s is not None and s.pack == "javis.zernio", channels.ids())
m = channels.module("zernio")
ui = {k["id"]: k for k in channels.cho_giao_dien()}.get("zernio") or {}
check("1. logo survives the SVG filter", "<rect" in (ui.get("logo_svg") or ""), ui.get("logo_svg"))
tf = ui.get("token_form") or {}
fields = tf.get("fields") or []
check("1. declared form: connection + API key + account select",
      [f["key"] for f in fields] == ["connection_id", "api_key", "account_id"], fields)
con = fields[0] if fields else {}
check("1. the connection select lists Connections-page connections and hides the key box",
      (con.get("options") or {}).get("url") == "/ext/zernio-inbox/connections" and con["options"].get("auto_single")
      and fields[1].get("hidden_when") == "connection_id" and fields[1].get("required_unless") == "connection_id", con)
if "open_connections" in (con.get("options") or {}):     # a Javis that draws the Open Connections button
    check("1. ...with the Open Connections button", con["options"]["open_connections"] is True, con)
sel = fields[2] if len(fields) > 2 else {}
check("1. the select loads from the plugin with the connection or the key and carries the network",
      (sel.get("options") or {}).get("url") == "/ext/zernio-inbox/accounts"
      and sel["options"].get("from") == ["connection_id", "api_key"] and sel["options"].get("network") == "network", sel)
check("1. the key never goes into a webhook query", not tf.get("webhook_params"), tf.get("webhook_params"))
check("1. text and file capabilities, no webhook", s.nl("tra_loi_tu_javis") and channels.can_send_file("zernio")
      and not ui.get("webhook"))

c = TestClient(main.app, base_url="http://127.0.0.1:8080")
r = c.post("/ext/zernio-inbox/accounts", data={"api_key": KEY})
j = r.json()
nets = {a["id"]: a["network"] for a in j.get("accounts") or []}
check("2. accounts with DMs only, X named x", r.status_code == 200 and nets == {TT: "tiktok", WC: "wechat",
                                                                                "acc_x_1": "x"}, j)
names = {a["id"]: a["name"] for a in j.get("accounts") or []}
check("2. a label says which network, and when Zernio needs a reconnect", names.get(TT) == "@shopnho · TikTok"
      and "@shopx · X" in names.get("acc_x_1", "") and len(names["acc_x_1"]) > len("@shopx · X"), names)
r = c.post("/ext/zernio-inbox/accounts", data={"api_key": "sk_wrong_SECRET"})
check("2. a refused key is a 400 that never echoes the key", r.status_code == 400 and "sk_wrong_SECRET" not in r.text
      and KEY not in r.text, r.text)

tok = json.dumps({"api_key": KEY, "account_id": TT})
r = c.post("/channels/accounts", data={"channel": "zernio", "token": tok, "label": "TikTok shop"})
j = r.json()
check("3. TikTok account created", r.status_code == 200 and j.get("ok"), r.text)
acc_id = j.get("id", "")
meta = (j.get("account") or {}).get("meta") or {}
check("3. public meta: network, platform, username, and no connection for a pasted key",
      meta == {"network": "tiktok", "platform": "tiktok", "username": "shopnho", "connection_id": ""}, meta)
r = c.post("/channels/accounts", data={"channel": "zernio", "token": json.dumps({"api_key": KEY, "account_id": WC}),
                                       "label": "WeChat"})
check("3. WeChat needs the duplicate acknowledgement (core WeChat channel)",
      r.status_code == 400 and r.json().get("code") == "network_covered_by_core", r.text)
r = c.post("/channels/accounts", data={"channel": "zernio", "token": json.dumps({"api_key": KEY, "account_id": WC}),
                                       "label": "WeChat", "dup_ack": "wechat"})
check("3. with the acknowledgement it is created", r.status_code == 200 and r.json().get("ok"), r.text)
r = c.post(f"/channels/accounts/{acc_id}/update", data={"token": json.dumps({"account_id": TT})})
check("3. an edit with an empty key keeps the saved key", r.status_code == 200
      and m.split_credentials(channel_accounts.get_token(acc_id))["api_key"] == KEY, r.text)
r = c.post(f"/channels/accounts/{acc_id}/update", data={"token": json.dumps({"api_key": KEY, "account_id": WC})})
check("3. an edit cannot repoint the account", r.status_code == 400
      and r.json().get("code") == "provider_identity_changed", r.text)
r = c.post("/channels/accounts", data={"channel": "zernio", "token": json.dumps({"api_key": KEY, "account_id":
                                                                                "acc_yt_1"}), "label": "YT"})
check("3. an account without DMs is refused", r.status_code == 400, r.text)


async def scenario():
    import httpx
    answers, events = [], []
    reply_text = ["Dạ shop còn hàng ạ"]

    async def answer(text, meta, progress):
        answers.append((text, dict(meta)))
        return {"text": reply_text[0], "files": []}

    async def event(kind, payload):
        events.append((kind, dict(payload)))

    def bot():
        return m.ZernioBot(tok, "", answer, event_fn=event, giau_trang_thai=True, account_id=acc_id,
                           download_dir=lambda chat: Path(STATE) / "dl")

    async def settle(b):
        for _ in range(50):
            live = [t for t in b._current.values() if t and not t.done()]
            if not live:
                return
            await asyncio.gather(*live, return_exceptions=True)

    add_msg(TT, "cv1", "incoming", "tin cũ hôm qua")
    b = bot()
    async with httpx.AsyncClient() as cl:
        n = await b.poll_once(cl)
        check("4. first look is history: nothing answered", n == 0 and not answers, answers)
        add_msg(TT, "cv1", "incoming", "Còn size M không shop?")
        n = await b.poll_once(cl)
        await settle(b)
        check("4. a new message is answered once", n == 1 and [a[0] for a in answers] == ["Còn size M không shop?"],
              answers)
        mt = answers[0][1] if answers else {}
        check("4. the turn carries chat, sender and network", mt.get("chat_id") == "cv1" and mt.get("network") ==
              "tiktok" and mt.get("user_name") == "Mai" and mt.get("user_id") == "u-cv1", mt)
        check("4. the answer went out as ONE message to the right account",
              [x[1] for x in DB["sent"]] == [{"accountId": TT, "message": "Dạ shop còn hàng ạ"}], DB["sent"])
        reads = sum(1 for x in DB["calls"] if x[1].endswith("/cv1/messages") and x[0] == "GET")
        await b.poll_once(cl)
        reads2 = sum(1 for x in DB["calls"] if x[1].endswith("/cv1/messages") and x[0] == "GET")
        check("4. Javis's own send is neither answered nor taken for staff", len(answers) == 1 and not events,
              (answers, events))
        await b.poll_once(cl)
        reads3 = sum(1 for x in DB["calls"] if x[1].endswith("/cv1/messages") and x[0] == "GET")
        check("4. a chat the trailing feed returns unchanged is not read again", reads3 == reads2,
              (reads, reads2, reads3))
        add_msg(TT, "cv1", "incoming", "Dạ shop còn hàng ạ")
        await b.poll_once(cl)
        await settle(b)
        check("4. a customer who repeats the bot's words is still heard", len(answers) == 2
              and answers[-1][0] == "Dạ shop còn hàng ạ", answers[-1:])
        answers.pop()
        add_msg(TT, "cv1", "outgoing", "Chị chờ em xíu", via="human")
        await b.poll_once(cl)
        check("4. a reply typed in the Zernio inbox makes the bot step aside", events and events[-1][0] == "staff_sent"
              and events[-1][1]["text"] == "Chị chờ em xíu" and events[-1][1]["account_id"] == acc_id, events)
        add_msg(TT, "cv1", "outgoing", "gửi từ điện thoại", via=None)
        await b.poll_once(cl)
        check("4. a reply sent from the shop's phone counts as staff too", events[-1][1]["text"] == "gửi từ điện thoại",
              events[-1:])
        k = len(events)
        add_msg(TT, "cv1", "outgoing", "Flash sale 12.12!", via="broadcast")
        add_msg(TT, "cv1", "incoming", "standby msg", standby=True)
        await b.poll_once(cl)
        await settle(b)
        check("4. broadcasts and standby messages are ignored", len(events) == k and len(answers) == 1,
              (events[k:], answers[1:]))
        for i in range(20):
            add_msg(TT, f"burst{i}", "incoming", f"hỏi {i}", name=f"Khách {i}")
        n1 = await b.poll_once(cl)
        await settle(b)
        n2 = await b.poll_once(cl)
        await settle(b)
        got = sorted(a[0] for a in answers if a[0].startswith("hỏi "))
        check("4. a burst of 20 chats is read over two looks, each answered once", n1 == 15 and n2 == 5
              and got == sorted(f"hỏi {i}" for i in range(20)), (n1, n2, len(got)))
        b.stop()
        b2 = bot()
        n = await b2.poll_once(cl)
        await settle(b2)
        check("4. a restart answers nothing again", n == 0, n)
        add_msg(TT, "cv1", "incoming", "Ship mấy ngày?")
        n = await b2.poll_once(cl)
        await settle(b2)
        check("4. ...and does not miss the next message", n == 1 and answers[-1][0] == "Ship mấy ngày?", answers[-1:])
        reply_text[0] = "x " * 900           # 1800 characters: TikTok caps a message at 1000 here
        add_msg(TT, "cv1", "incoming", "dài")
        before = len(DB["sent"])
        await b2.poll_once(cl)
        await settle(b2)
        check("4. a long answer on TikTok is split under its cap", len(DB["sent"]) - before == 2
              and all(len(x[1]["message"]) <= 1000 for x in DB["sent"][before:]), len(DB["sent"]) - before)
        b2.stop()

    tk = {"id": acc_id, "token": tok, "meta": {"network": "tiktok"}}
    ok, err = await m.gui(tk, "cv1", "**Dạ** chị cho em xin mã đơn")
    check("5. gui sends plain text from the inbox", ok and DB["sent"][-1][1] == {
        "accountId": TT, "message": "Dạ chị cho em xin mã đơn"}, (ok, err, DB["sent"][-1:]))
    img = Path(STATE) / "sp.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
    ok, err = await m.send_file(tk, "cv1", str(img), "Mẫu này ạ")
    check("5. send_file posts the file as multipart `attachment` with the caption", ok and DB["sent"][-1][1] == {
        "multipart": True, "has_attachment": True, "message": "Mẫu này ạ"}, (ok, err, DB["sent"][-1:]))
    bad = m.ZernioBot(json.dumps({"api_key": "sk_revoked_SECRET", "account_id": TT}), "", answer,
                      giau_trang_thai=True, account_id=acc_id)
    bad.start()
    for _ in range(40):
        await asyncio.sleep(0.05)
        if bad.status == "error":
            break
    check("5. a revoked key puts the bot in error, key not shown", bad.status == "error" and bad.last_error
          and "sk_revoked_SECRET" not in bad.last_error, (bad.status, bad.last_error))
    bad.stop()


asyncio.run(scenario())


# ---- 8. bot switched off, or a stranger writes: DMs still land in the inbox, no AI (issue #2515) -------------------
async def filing():
    import httpx
    import chatbot_runtime
    import chatbot_store
    import conversations
    check("8. the channel says it may keep filing while its bot is off", getattr(m.ZernioBot, "FILES_WHILE_OFF", False))
    if not hasattr(chatbot_runtime, "start_filing"):
        print("skip 8. this Javis OS has no filing while off (needs a release after 0.751.0)")
        return

    async def no_model(*a, **k):
        raise AssertionError("no model may run for a filed message")

    chatbot_runtime.wire(answer=no_model, brain_root=lambda b: STATE, read_agent=lambda br, slug: ({}, ""))
    bid, err = chatbot_store.create_bot({"name": "Shop IG", "agent_slug": "tro-ly", "brain": "b",
                                         "account_ids": [acc_id]})
    check("8. a bot on the TikTok account", bid and not err, err)
    sent0 = len(DB["sent"])
    check("8. switched off: one filing reader for the account", chatbot_runtime.start_filing(bid) == 1,
          chatbot_runtime._FILING)
    tb = (chatbot_runtime._FILING.get(bid) or {}).get(acc_id)
    tb.stop()                       # driven by hand below instead of its timer
    tb._stop = False
    async with httpx.AsyncClient() as cl:
        await tb.poll_once(cl)
        add_msg(TT, "cv-off", "incoming", "Shop ơi còn áo đen không", name="Lan")
        await tb.poll_once(cl)
    rows = conversations.tin_gan_day("zernio", acc_id, "cv-off")
    check("8. a DM while the bot is off is in the inbox", any("áo đen" in (r.get("text") or "") for r in rows), rows)
    check("8. ...and nothing was sent to the customer", len(DB["sent"]) == sent0, DB["sent"][sent0:])
    chatbot_runtime.stop_bot(bid)
    check("8. stopping the bot stops the filing", bid not in chatbot_runtime._FILING)

    ok, err = chatbot_store.update_bot(bid, {"audience": "chon", "people": "someone-else"})
    check("8. the bot answers chosen people only", ok, err)
    answers = []

    async def answer(text, meta, progress):
        answers.append(text)
        return {"text": "should not be sent", "files": []}

    live = m.ZernioBot(tok, "", answer, giau_trang_thai=True, account_id=acc_id,
                       precheck_fn=chatbot_runtime._gan_tai_khoan(chatbot_runtime._make_precheck_fn(bid), acc_id, 1))
    async with httpx.AsyncClient() as cl:
        await live.poll_once(cl)
        add_msg(TT, "cv-la", "incoming", "Cho mình hỏi giá", name="Người lạ")
        await live.poll_once(cl)
    rows = conversations.tin_gan_day("zernio", acc_id, "cv-la")
    check("8. a stranger's DM is not answered", not answers and len(DB["sent"]) == sent0, (answers, DB["sent"][sent0:]))
    check("8. ...but is in the inbox as a normal chat staff can answer",
          any("hỏi giá" in (r.get("text") or "") for r in rows), rows)
    chatbot_store.delete_bot(bid)


asyncio.run(filing())
# ---- 6. network logos: every declared logo survives the core's SVG filter ----------------------------------------
check("6. the channel declares its networks' logos", {"line", "bluesky", "reddit", "discord", "imessage"} <= set(m.NETWORK_LOGOS)
      and "_doc" not in m.NETWORK_LOGOS, sorted(m.NETWORK_LOGOS))
bad = [k for k, v in m.NETWORK_LOGOS.items() if v.get("logo_svg") and not channels._clean_svg(v["logo_svg"])]
check("6. no logo is refused by the core's SVG filter", not bad, bad)
check("6. every logo stays under the core's size cap", all(len(v.get("logo_svg") or "") <= 8000
                                                          for v in m.NETWORK_LOGOS.values()))
if hasattr(channels, "_network_logos"):        # a Javis that reads NETWORK_LOGOS (javis-os#1999)
    nl = {n["id"]: n for n in ({k["id"]: k for k in channels.cho_giao_dien()}.get("zernio") or {}).get("network_logos")}
    check("6. the inbox gets LINE with its logo and SMS by name", nl.get("line", {}).get("logo_svg")
          and nl.get("sms", {}).get("nhan") == "SMS", sorted(nl))
check("5. bearer tokens are redacted", "SECRET" not in m._redact("Authorization: Bearer sk_SECRET_x"))
ok, why = m.clean_settings({"poll_seconds": 5})
check("5. poll interval below Zernio's budget is refused", ok is None and why, (ok, why))
# ---- 7. reuse the Zernio connection of the Connections page -------------------------------------------------------
import mcp_store  # noqa: E402
r = c.get("/ext/zernio-inbox/connections")
check("7. no connection yet: an empty list", r.status_code == 200 and r.json().get("connections") == [], r.text)
cid, err = mcp_store.add_connection("zernio", {"label": "Zernio shop", "fields": {"api_key": KEY}})
check("7. a Zernio connection on the Connections page", cid and not err, err)
r = c.get("/ext/zernio-inbox/connections")
check("7. the form lists it by id and label, never the key", r.status_code == 200
      and r.json().get("connections") == [{"id": cid, "label": "Zernio shop"}] and KEY not in r.text, r.text)
r = c.post("/ext/zernio-inbox/accounts", data={"connection_id": cid})
check("7. accounts load through the connection", r.status_code == 200
      and {a["id"] for a in r.json().get("accounts") or []} == {TT, WC, "acc_x_1"} and KEY not in r.text, r.text)
r = c.post("/ext/zernio-inbox/accounts", data={"connection_id": "nope"})
check("7. an unknown connection is a 400 with a clear message", r.status_code == 400 and r.json().get("error"), r.text)
r = c.post("/ext/zernio-inbox/accounts", data={})
check("7. neither a connection nor a key is a 400", r.status_code == 400, r.text)
r = c.post("/channels/accounts", data={"channel": "zernio", "label": "X",
                                       "token": json.dumps({"connection_id": "nope", "account_id": "acc_x_1"})})
check("7. an account on an unknown connection is refused", r.status_code == 400
      and r.json().get("code") == "connection_not_found", r.text)
r = c.post("/channels/accounts", data={"channel": "zernio", "label": "X",
                                       "token": json.dumps({"connection_id": cid, "account_id": "acc_x_1"})})
j = r.json()
check("7. an account created on the connection", r.status_code == 200 and j.get("ok"), r.text)
xid = j.get("id", "")
stored = json.loads(channel_accounts.get_token(xid) or "{}")
check("7. it stores the connection id, not the key", stored == {"account_id": "acc_x_1", "connection_id": cid}, stored)
check("7. the edit form gets the connection back", ((j.get("account") or {}).get("meta") or {}).get("connection_id")
      == cid, j.get("account"))
r = c.post(f"/channels/accounts/{xid}/update", data={"token": json.dumps({"account_id": "acc_x_1"})})
check("7. an edit leaving both empty keeps the connection", r.status_code == 200
      and json.loads(channel_accounts.get_token(xid))["connection_id"] == cid, r.text)


async def reuse():
    import httpx
    global KEY
    tk = {"id": xid, "token": channel_accounts.get_token(xid), "meta": {"network": "x"}}
    ok, err = await m.gui(tk, "cvx", "Chào bạn")
    check("7. the inbox sends with the connection's key", ok and DB["sent"][-1][1] == {
        "accountId": "acc_x_1", "message": "Chào bạn"}, (ok, err))
    KEY = "sk_live_ROTATED"                    # the owner made a new key on zernio.com...
    mcp_store.update_connection(cid, {"fields": {"api_key": KEY}})   # ...and pasted it on the Connections page
    m._KEYS.clear()                            # past KEY_TTL
    ok, err = await m.gui(tk, "cvx", "Vẫn gửi được")
    check("7. a key changed on the Connections page carries over", ok, err)
    b = m.ZernioBot(tk["token"], "", None, giau_trang_thai=True, account_id=xid)
    async with httpx.AsyncClient() as cl:
        await b.poll_once(cl)
    check("7. the poller reads with the connection's key", b._state is not None and b._state["baseline"] is not None)
    mcp_store.delete_connection(cid)
    m._KEYS.clear()
    ok, err = await m.gui(tk, "cvx", "x")
    check("7. a removed connection says so, without a key", not ok and "Zernio" in err and KEY not in err
          and ("Kết nối" in err or "Connections" in err), err)
    b.start()
    for _ in range(40):
        await asyncio.sleep(0.05)
        if b.status == "error":
            break
    check("7. ...and stops the poller with that message", b.status == "error" and KEY not in b.last_error
          and b.last_error, (b.status, b.last_error))
    b.stop()


asyncio.run(reuse())
srv.shutdown()
print()
print("FAILED: " + ", ".join(fails) if fails else "all ok")
raise SystemExit(1 if fails else 0)
