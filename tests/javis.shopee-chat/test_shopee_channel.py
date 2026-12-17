"""The Shopee inbox channel of javis.shopee-chat (channels/shopee.py + plugins/shopee-inbox).

    JAVIS_OS_DIR=../javis-os python tests/javis.shopee-chat/test_shopee_channel.py

No network: a fake Shopee Open Platform on 127.0.0.1 stands in for partner.shopeemobile.com (JAVIS_SHOPEE_API, loopback
only). The fake checks every request's signature with the v2 algorithm of Shopee's docs, so a wrong signature fails
here as it would on Shopee. Checked through Javis's own routes and the transport:
1. The channel loads with its logo, its declared form (Partner ID, key, shop select) and no secret in a URL.
2. Signing matches a hand-computed example; the info box shows the redirect domain and the authorization link.
3. Authorization: Load shops saves the app (key encrypted on disk) and says what to do while no shop is authorized;
   the authorize link redirects to Shopee's auth_partner with a signed redirect back to this Javis carrying a state;
   the callback refuses a bad state, exchanges the code, reads the shop's name and stores the tokens encrypted; Load
   shops then lists the shop.
4. An account is created through POST /channels/accounts; the account holds no secret.
5. The poller: history is not answered; a buyer's text is answered once to the buyer's id; product and order cards
   become context; Javis's own reply and Shopee's auto-reply are ignored; a staff reply makes the bot step aside; a
   restart answers nothing again; an expiring token is refreshed (the refresh token rotates) and two refreshes at once
   spend it once.
6. Inbox replies (text, image upload), a missing SellerChat permission says so, nothing leaks a secret.
"""
import asyncio
import hashlib
import hmac
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

STORE = Path(__file__).resolve().parents[2]
PACK = STORE / "packs" / "javis.shopee-chat"
ROOT = Path(os.environ.get("JAVIS_OS_DIR") or (STORE.parent / "javis-os")).resolve()
SERVER = ROOT / "server"
if not (SERVER / "channels" / "__init__.py").is_file():
    raise SystemExit(f"Javis OS checkout not found at {ROOT} (set JAVIS_OS_DIR)")
sys.path.insert(0, str(SERVER))

STATE = tempfile.mkdtemp(prefix="javis-shopee-channel-")
os.environ["JAVIS_STATE_DIR"] = STATE
os.environ["JAVIS_ALLOWED_HOSTS"] = "javis.example.com"

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (("  [" + str(extra)[:500] + "]") if extra and not cond else ""))
    if not cond:
        fails.append(name)


PARTNER_ID, PARTNER_KEY, SHOP_ID = "2001234", "shpk4d5e6f7SECRET", "880011"
DB = {"access": {}, "refresh": {}, "n": 0, "convs": {}, "msgs": {}, "sent": [], "uploads": 0, "bad_sign": 0,
      "refreshes": 0, "life": 14400, "permission": True, "revoked": set(),
      "directions": set()}


def shp_sign(path, ts, token="", shop=""):
    return hmac.new(PARTNER_KEY.encode(), f"{PARTNER_ID}{path}{ts}{token}{shop}".encode(), hashlib.sha256).hexdigest()


def new_tokens():
    DB["n"] += 1
    a, r = f"acc{DB['n']}", f"ref{DB['n']}"
    DB["access"][a] = True
    DB["refresh"][r] = True
    return {"access_token": a, "refresh_token": r, "expire_in": DB["life"], "request_id": "x", "error": "",
            "message": ""}


def add_msg(buyer, kind, content, from_shop=False, name="linh.nguyen", source="", conv=None):
    DB["n"] += 1
    mid = str(10 ** 18 + DB["n"])
    conv = conv or "c" + buyer
    DB["msgs"].setdefault(conv, []).append({
        "message_id": mid, "message_type": kind, "content": content, "conversation_id": conv,
        "from_id": 1 if from_shop else int(buyer), "from_shop_id": int(SHOP_ID) if from_shop else 0,
        "to_id": int(buyer) if from_shop else 1, "to_shop_id": 0 if from_shop else int(SHOP_ID),
        "created_timestamp": int(time.time()), "source": source, "status": "normal"})
    DB["convs"][conv] = {"conversation_id": conv, "to_id": int(buyer), "to_name": name, "shop_id": int(SHOP_ID),
                         "latest_message_id": mid, "latest_message_type": kind,
                         "last_message_timestamp": time.time_ns()}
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
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        p = u.path
        if p == "/api/v2/shop/auth_partner":
            ok = q.get("partner_id") == PARTNER_ID and q.get("sign") == shp_sign(p, q.get("timestamp"))
            if not ok:
                DB["bad_sign"] += 1
            return self._json(200, {"ok": ok, "redirect": q.get("redirect")})
        if p.startswith("/api/v2/auth/"):
            if q.get("partner_id") != PARTNER_ID or q.get("sign") != shp_sign(p, q.get("timestamp")):
                DB["bad_sign"] += 1
                return self._json(200, {"error": "error_auth", "message": "Wrong sign."})
            b = json.loads(raw or b"{}")
            if b.get("partner_id") != int(PARTNER_ID) or b.get("shop_id") != int(SHOP_ID):
                return self._json(200, {"error": "error_param", "message": "bad ids"})
            if p == "/api/v2/auth/token/get":
                if b.get("code") != "SHPCODE":
                    return self._json(200, {"error": "error_auth", "message": "Invalid code"})
                return self._json(200, new_tokens())
            if p == "/api/v2/auth/access_token/get":
                if not DB["refresh"].pop(b.get("refresh_token"), None):   # a refresh token works once
                    return self._json(200, {"error": "error_auth", "message": "Invalid refresh_token"})
                DB["refreshes"] += 1
                return self._json(200, new_tokens())
        tok = q.get("access_token", "")
        if (q.get("partner_id") != PARTNER_ID or q.get("shop_id") != SHOP_ID
                or q.get("sign") != shp_sign(p, q.get("timestamp"), tok, SHOP_ID)):
            DB["bad_sign"] += 1
            return self._json(200, {"error": "error_auth", "message": "Wrong sign."})
        if tok not in DB["access"] or tok in DB["revoked"]:
            return self._json(200, {"error": "invalid_acceess_token", "message": "Invalid access_token."})
        if p == "/api/v2/shop/get_shop_info":
            return self._json(200, {"error": "", "shop_name": "Shop Demo Shopee", "region": "VN", "status": "NORMAL"})
        if p.startswith("/api/v2/sellerchat/") and not DB["permission"]:
            return self._json(200, {"error": "error_permission", "message": "No permission."})
        if p == "/api/v2/sellerchat/get_conversation_list":
            # As Shopee answers with no next_timestamp_nano (issue #2290): "older" pages back from now, newest first;
            # "latest" pages forward from the shop's first chat, so its first page is the oldest chats.
            DB["directions"].add(q.get("direction"))
            cs = sorted(DB["convs"].values(), key=lambda c: c["last_message_timestamp"],
                        reverse=q.get("direction") == "older")
            return self._json(200, {"error": "", "response": {"conversations": cs[: int(q.get("page_size", 25))],
                                                              "page_result": {"more": False}}})
        if p == "/api/v2/sellerchat/get_message":
            ms = sorted(DB["msgs"].get(q.get("conversation_id"), []), key=lambda m: m["message_id"], reverse=True)
            return self._json(200, {"error": "", "response": {"messages": ms[: int(q.get("page_size", 25))]}})
        if p == "/api/v2/sellerchat/upload_image":
            if b'name="file"' not in raw:
                return self._json(200, {"error": "error_param", "message": "file missing"})
            DB["uploads"] += 1
            return self._json(200, {"error": "", "response": {"url": "https://cf.shopee/img1", "thumbnail": "t"}})
        if p == "/api/v2/sellerchat/send_message":
            b = json.loads(raw or b"{}")
            DB["sent"].append(b)
            mid = add_msg(str(b["to_id"]), b["message_type"], b["content"], from_shop=True)
            return self._json(200, {"error": "", "response": {"message_id": mid, "to_id": b["to_id"]}})
        return self._json(404, {"error": "error_not_found", "message": p})

    do_GET = _route
    do_POST = _route


srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_address[1]}"
os.environ["JAVIS_SHOPEE_API"] = BASE

import main  # noqa: E402
import packs  # noqa: E402
import channels  # noqa: E402
import channel_accounts  # noqa: E402
from plugins_host import _digest_thu_muc  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

dest = Path(STATE) / "packs" / "javis.shopee-chat"
shutil.copytree(PACK, dest)
packs.LEDGER.write_text(json.dumps({"javis.shopee-chat": {"enabled": True, "code_digest": _digest_thu_muc(dest)}}))
packs.invalidate()
channels.reload_registry()

# ---- 1. load ---------------------------------------------------------------------------------------------------------
s = channels.spec("shopee")
m = channels.module("shopee")
check("1. pack channel loaded", s is not None and s.pack == "javis.shopee-chat", channels.ids())
ui = {k["id"]: k for k in channels.cho_giao_dien()}.get("shopee") or {}
check("1. logo survives the SVG filter", "<rect" in (ui.get("logo_svg") or "") and "<path" in ui["logo_svg"])
tf = ui.get("token_form") or {}
check("1. declared form", [f["key"] for f in tf.get("fields") or []] == ["partner_id", "partner_key", "shop_id"], tf)
check("1. only the Partner ID goes into the webhook-info query", tf.get("webhook_params") == {"partner_id": "partner_id"},
      tf.get("webhook_params"))

# ---- 2. signing and the form's info box ------------------------------------------------------------------------------
want = hmac.new(b"k", b"1/api/v2/x99tok42", hashlib.sha256).hexdigest()
check("2. signature: partner id + path + timestamp + token + shop id", m.sign("k", "1", "/api/v2/x", 99, "tok", "42")
      == want)
c = TestClient(main.app, base_url="https://javis.example.com")
r = c.get("/channels/webhook-info", params={"channel": "shopee", "partner_id": PARTNER_ID})
j = r.json()
check("2. info box: redirect domain and authorization link", r.status_code == 200
      and any(x["value"] == "https://javis.example.com" for x in j.get("extra") or [])
      and any(x["value"].endswith("/ext/shopee-inbox/authorize?partner_id=" + PARTNER_ID) for x in j.get("extra") or []),
      j)

# ---- 3. authorization ------------------------------------------------------------------------------------------------
r = c.post("/ext/shopee-inbox/shops", data={"partner_id": PARTNER_ID, "partner_key": PARTNER_KEY})
check("3. Load shops before any authorization says what to do", r.status_code == 400 and "cấp quyền" in r.text, r.text)
r = c.post("/ext/shopee-inbox/shops", data={"partner_id": "abc", "partner_key": "x"})
check("3. a Partner ID that is not a number is refused", r.status_code == 400)
disk = (Path(STATE) / "plugin-data" / "shopee-inbox" / "credentials.json").read_text()
check("3. the partner key is stored, never in clear", PARTNER_KEY not in disk and PARTNER_ID in disk, disk[:200])
r = c.get("/ext/shopee-inbox/authorize", params={"partner_id": PARTNER_ID}, follow_redirects=False)
loc = r.headers.get("location", "")
check("3. the authorize link sends the owner to Shopee's auth_partner", r.status_code == 302
      and loc.startswith(BASE + "/api/v2/shop/auth_partner?partner_id=" + PARTNER_ID), loc)
import httpx  # noqa: E402
fake = httpx.get(loc).json() if loc.startswith(BASE) else {}
red = urlparse(fake.get("redirect") or "")
state = parse_qs(red.query).get("state", [""])[0]
check("3. ...signed, redirecting back to this Javis's callback with a state", fake.get("ok") and
      f"{red.scheme}://{red.netloc}{red.path}" == "https://javis.example.com/ext/shopee-inbox/callback" and state, fake)
r = c.get("/ext/shopee-inbox/callback", params={"code": "SHPCODE", "shop_id": SHOP_ID, "state": "forged"})
check("3. the callback refuses a state Javis did not make", r.status_code == 200 and "Shop Demo" not in r.text)
r = c.get("/ext/shopee-inbox/callback", params={"code": "SHPCODE", "shop_id": SHOP_ID, "state": state})
check("3. the callback exchanges the code and names the shop", r.status_code == 200 and "Shop Demo Shopee" in r.text,
      r.text[:300])
check("3. the status page follows the dashboard's theme choice, not the system's",
      "javis.theme" in r.text and "prefers-color-scheme" not in r.text)
r = c.get("/ext/shopee-inbox/callback", params={"code": "SHPCODE", "shop_id": SHOP_ID, "state": state})
check("3. a state works once", "Shop Demo Shopee" not in r.text)
disk = (Path(STATE) / "plugin-data" / "shopee-inbox" / "credentials.json").read_text()
check("3. tokens are stored encrypted", "acc1" not in disk and "ref1" not in disk and "Shop Demo Shopee" in disk)
r = c.post("/ext/shopee-inbox/shops", data={"partner_id": PARTNER_ID})
check("3. Load shops now lists the shop (the saved key is reused)", r.status_code == 200
      and r.json().get("shops") == [{"id": SHOP_ID, "name": "Shop Demo Shopee (VN)", "network": "shopee"}], r.text)

# ---- 4. account ------------------------------------------------------------------------------------------------------
tok = json.dumps({"partner_id": PARTNER_ID, "partner_key": PARTNER_KEY, "shop_id": SHOP_ID})
r = c.post("/channels/accounts", data={"channel": "shopee", "token": tok, "label": "Shopee"})
j = r.json()
check("4. account created", r.status_code == 200 and j.get("ok"), r.text)
acc_id = j.get("id", "")
stored = channel_accounts.get_token(acc_id)
check("4. the account holds no secret", json.loads(stored) == {"partner_id": PARTNER_ID, "shop_id": SHOP_ID}, stored)
check("4. public meta: network and shop name", ((j.get("account") or {}).get("meta") or {}).get("network") == "shopee"
      and j["account"]["meta"].get("shop_name") == "Shop Demo Shopee", j.get("account"))


# ---- 5. poller -------------------------------------------------------------------------------------------------------
async def scenario():
    import httpx
    answers, events = [], []

    async def answer(text, meta, progress):
        answers.append((text, dict(meta)))
        return {"text": "Dạ **shop** còn hàng ạ", "files": []}

    async def event(kind, payload):
        events.append((kind, dict(payload)))

    async def settle(b):
        for _ in range(50):
            live = [t for t in b._current.values() if t and not t.done()]
            if not live:
                return
            await asyncio.gather(*live, return_exceptions=True)

    bot = lambda: m.ShopeeBot(stored, "", answer, event_fn=event, giau_trang_thai=True, account_id=acc_id,
                              download_dir=lambda chat: Path(STATE) / "dl")
    for i in range(30):                 # a shop with more chats than one page: the new ones must still be seen
        add_msg(str(8000 + i), "text", {"text": "chat cũ"}, name=f"old{i}")
    add_msg("5001", "text", {"text": "tin cũ"})
    b = bot()
    async with httpx.AsyncClient() as cl:
        n = await b.poll_once(cl)
        check("5. first look is history", n == 0 and not answers)
        add_msg("5001", "text", {"text": "Váy này còn size S không shop?"})
        n = await b.poll_once(cl)
        await settle(b)
        check("5. a buyer's text is answered once", n == 1 and [a[0] for a in answers] ==
              ["Váy này còn size S không shop?"], answers)
        mt = answers[0][1] if answers else {}
        check("5. the turn carries the buyer's id, name and network", mt.get("chat_id") == "5001"
              and mt.get("network") == "shopee" and mt.get("user_name") == "linh.nguyen", mt)
        check("5. the reply went to the buyer's id as plain text", DB["sent"] and DB["sent"][-1] == {
            "to_id": 5001, "message_type": "text", "content": {"text": "Dạ shop còn hàng ạ"}}, DB["sent"][-1:])
        await b.poll_once(cl)
        check("5. Javis's own reply is neither answered nor staff", len(answers) == 1 and not events, (answers, events))
        add_msg("5001", "item", {"shop_id": int(SHOP_ID), "item_id": 24680})
        add_msg("5001", "text", {"text": "Cảm ơn bạn đã nhắn tin, shop sẽ trả lời ngay"}, from_shop=True,
                source="auto_reply")
        add_msg("5001", "order", {"shop_id": int(SHOP_ID), "order_sn": "2411309ABCD"})
        await b.poll_once(cl)
        await settle(b)
        check("5. product and order cards become context, Shopee's auto-reply is not staff",
              any("24680" in a[0] for a in answers) and any("2411309ABCD" in a[0] for a in answers) and not events,
              (answers[-2:], events))
        add_msg("5001", "text", {"text": "Chị đợi em kiểm kho nhé"}, from_shop=True)
        await b.poll_once(cl)
        check("5. a staff reply goes to the inbox as staff", events and events[-1][0] == "staff_sent"
              and events[-1][1]["text"] == "Chị đợi em kiểm kho nhé" and events[-1][1]["chat_id"] == "5001", events)
        b.stop()
        b2 = bot()
        n = await b2.poll_once(cl)
        check("5. a restart answers nothing again", n == 0)

        def expire_soon():
            d = m._load()
            d["shops"][f"{PARTNER_ID}:{SHOP_ID}"]["access_expires"] = time.time() + 60
            m._save(d)
        expire_soon()
        b2._creds = None
        add_msg("6002", "text", {"text": "Ship về Đà Nẵng mấy ngày?"}, name="nam.tran")
        n = await b2.poll_once(cl)
        await settle(b2)
        check("5. a new chat is answered", n == 1 and answers[-1][0] == "Ship về Đà Nẵng mấy ngày?", answers[-1:])
        now = m.shop_creds(PARTNER_ID, SHOP_ID)
        check("5. an expiring token was refreshed and the new pair stored", DB["refreshes"] == 1
              and now["access_token"] == b2._creds["access_token"] != "acc1" and now["refresh_token"] != "ref1",
              (DB["refreshes"], now.get("access_token")))
        expire_soon()
        c1, c2 = m.shop_creds(PARTNER_ID, SHOP_ID), m.shop_creds(PARTNER_ID, SHOP_ID)
        await asyncio.gather(m.refresh(cl, c1), m.refresh(cl, c2))
        check("5. two refreshes at once spend the refresh token once", DB["refreshes"] == 2
              and c1["access_token"] == c2["access_token"], (DB["refreshes"], c1["access_token"], c2["access_token"]))
        b2.stop()

    tk = {"id": acc_id, "token": stored}
    ok, err = await m.gui(tk, "6002", "Dạ 2 đến 3 ngày ạ")
    check("6. gui sends text to the buyer", ok and DB["sent"][-1]["to_id"] == 6002, (ok, err))
    img = Path(STATE) / "a.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
    ok, err = await m.send_file(tk, "6002", str(img))
    check("6. send_file uploads then sends an image", ok and DB["uploads"] == 1 and DB["sent"][-1] == {
        "to_id": 6002, "message_type": "image", "content": {"image_url": "https://cf.shopee/img1"}}, (ok, err))
    ok, err = await m.send_file(tk, "6002", str(Path(STATE) / "x.pdf"))
    check("6. a document is refused before anything is sent", not ok)
    ok, err = await m.gui(tk, "not-a-buyer", "hi")
    check("6. a chat id that is not a buyer id is refused", not ok)
    DB["permission"] = False
    v = await m.verify_token(stored)
    check("6. no SellerChat permission: the account check says Shopee must open it", not v["ok"]
          and "SellerChat" in v["error"], v)
    DB["permission"] = True
    for t in list(DB["access"]):
        DB["revoked"].add(t)
    bad = bot()
    bad.start()
    for _ in range(40):
        await asyncio.sleep(0.05)
        if bad.status == "error":
            break
    check("6. a revoked token puts the bot in error without leaking it", bad.status == "error"
          and not any(t in bad.last_error for t in DB["access"]) and PARTNER_KEY not in bad.last_error,
          (bad.status, bad.last_error))
    bad.stop()


asyncio.run(scenario())
check("6. every request was correctly signed", DB["bad_sign"] == 0, DB["bad_sign"])
check("6. the chat list is always read newest first", DB["directions"] == {"older"}, DB["directions"])
check("6. secrets are redacted", "SECRET" not in m._redact("x?partner_key=abcSECRET&access_token=zz", "abcSECRET"))
srv.shutdown()
print()
print("FAILED: " + ", ".join(fails) if fails else "all ok")
raise SystemExit(1 if fails else 0)
