"""The TikTok Shop inbox channel of javis.tiktok-shop-chat (channels/tiktok_shop.py + plugins/tiktok-shop-inbox).

    JAVIS_OS_DIR=../javis-os python tests/javis.tiktok-shop-chat/test_tiktok_shop_channel.py

No network: a fake TikTok Shop on 127.0.0.1 stands in for the API, token and authorization hosts (JAVIS_TTS_*, loopback
only). The fake checks every request's signature with the algorithm of TikTok Shop's docs, so a wrong signature fails
here as it would on TikTok Shop. Checked through Javis's own routes and the transport:
1. The channel loads with its logo, its declared form (App key, secret, Service ID, shop select) and no secret in a URL.
2. Signing matches a hand-computed example; the webhook-info box shows the redirect address and the authorization link.
3. Authorization: Load shops saves the app (secret encrypted on disk) and says what to do while no shop is authorized;
   the authorize link redirects to TikTok Shop with a state; the callback refuses a bad state, exchanges the code, lists
   the shops (cipher) and stores the tokens encrypted; Load shops then lists the shop.
4. An account is created through POST /channels/accounts; the account holds no secret.
5. The poller: history is not answered; a buyer's text is answered once, signed, with the shop cipher; product and
   order cards become context; Javis's own reply and the system's messages are ignored; a staff reply makes the bot step
   aside; a restart answers nothing again; an expiring access token is refreshed and stored.
6. Inbox replies (text, image upload), a revoked token stops the poller with a clear error, nothing leaks a secret.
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
PACK = STORE / "packs" / "javis.tiktok-shop-chat"
ROOT = Path(os.environ.get("JAVIS_OS_DIR") or (STORE.parent / "javis-os")).resolve()
SERVER = ROOT / "server"
if not (SERVER / "channels" / "__init__.py").is_file():
    raise SystemExit(f"Javis OS checkout not found at {ROOT} (set JAVIS_OS_DIR)")
sys.path.insert(0, str(SERVER))

STATE = tempfile.mkdtemp(prefix="javis-tts-channel-")
os.environ["JAVIS_STATE_DIR"] = STATE
os.environ["JAVIS_ALLOWED_HOSTS"] = "javis.example.com"

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (("  [" + str(extra)[:500] + "]") if extra and not cond else ""))
    if not cond:
        fails.append(name)


APP_KEY, APP_SECRET, SERVICE_ID = "6abc123", "appsecretSECRET", "7311"
SHOP_ID, CIPHER = "7495", "ROW_cipherXYZ"
DB = {"tokens": {}, "convs": {}, "msgs": {}, "n": 0, "sent": [], "uploads": 0, "bad_sign": 0, "refreshes": 0,
      "expire_in": None, "revoked": set()}


def tts_sign(secret, path, query, body):
    s = secret + path + "".join(f"{k}{query[k]}" for k in sorted(query) if k not in ("sign", "access_token"))
    return hmac.new(secret.encode(), (s + body + secret).encode(), hashlib.sha256).hexdigest()


def add_msg(conv, role, kind, content, nick="Linh"):
    DB["n"] += 1
    mid = f"7{DB['n']:05d}"
    DB["msgs"].setdefault(conv, []).append({"id": mid, "type": kind, "content": json.dumps(content),
                                            "create_time": int(time.time()),
                                            "sender": {"role": role, "nickname": nick if role == "BUYER" else "Shop",
                                                       "im_user_id": "im-" + role}})
    DB["convs"][conv] = {"id": conv, "can_send_message": True,
                         "participants": [{"role": "BUYER", "nickname": nick, "user_id": "u-" + conv},
                                          {"role": "SHOP", "nickname": "Shop"}],
                         "latest_message": {"id": mid}}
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
        if u.path == "/open/authorize":            # the authorization page: send the owner back with a code
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(q).encode())
            return
        if u.path.startswith("/api/v2/token/"):
            if q.get("app_key") != APP_KEY or q.get("app_secret") != APP_SECRET:
                return self._json(200, {"code": 36004004, "message": "invalid app"})
            if u.path.endswith("/get") and q.get("auth_code") != "CODE123":
                return self._json(200, {"code": 36004005, "message": "invalid auth_code"})
            if u.path.endswith("/refresh"):
                DB["refreshes"] += 1
            tok = f"atok{len(DB['tokens']) + 1}"
            DB["tokens"][tok] = True
            exp = DB["expire_in"] or int(time.time()) + 7 * 86400
            return self._json(200, {"code": 0, "message": "success", "data": {
                "access_token": tok, "access_token_expire_in": exp, "refresh_token": "rtok" + tok,
                "refresh_token_expire_in": int(time.time()) + 365 * 86400, "seller_name": "Shop Demo"}})
        # Partner API: check the signature and the token like TikTok Shop does.
        body = "" if (self.headers.get("Content-Type") or "").startswith("multipart/") else raw.decode()
        if q.get("sign") != tts_sign(APP_SECRET, u.path, q, body) or q.get("app_key") != APP_KEY:
            DB["bad_sign"] += 1
            return self._json(200, {"code": 106001, "message": "invalid sign"})
        tok = self.headers.get("x-tts-access-token") or ""
        if tok not in DB["tokens"] or tok in DB["revoked"]:
            return self._json(200, {"code": 105002, "message": "access token is expired"})
        if u.path == "/authorization/202309/shops":
            return self._json(200, {"code": 0, "data": {"shops": [
                {"id": SHOP_ID, "name": "Shop Demo VN", "region": "VN", "cipher": CIPHER, "code": "VNLC"}]}})
        if q.get("shop_cipher") != CIPHER:
            return self._json(200, {"code": 106011, "message": "missing shop_cipher"})
        p = u.path
        if p == "/customer_service/202309/conversations":
            return self._json(200, {"code": 0, "data": {"conversations": list(DB["convs"].values())}})
        if p == "/customer_service/202309/images/upload":
            DB["uploads"] += 1
            return self._json(200, {"code": 0, "data": {"url": "https://img/1.jpg", "width": 10, "height": 10}})
        parts = p.split("/")
        if len(parts) == 6 and parts[4] and parts[5] == "messages":
            conv = parts[4]
            if self.command == "GET":
                ms = sorted(DB["msgs"].get(conv, []), key=lambda m: m["id"], reverse=True)[: int(q.get("page_size", 20))]
                return self._json(200, {"code": 0, "data": {"messages": ms}})
            b = json.loads(raw or b"{}")
            DB["sent"].append((conv, b))
            mid = add_msg(conv, "SHOP", b["type"], json.loads(b["content"]))
            return self._json(200, {"code": 0, "data": {"message_id": mid}})
        return self._json(404, {"code": 404, "message": "not found"})

    do_GET = _route
    do_POST = _route


srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_address[1]}"
for k in ("JAVIS_TTS_API", "JAVIS_TTS_AUTH", "JAVIS_TTS_AUTHORIZE"):
    os.environ[k] = BASE

import main  # noqa: E402
import packs  # noqa: E402
import channels  # noqa: E402
import channel_accounts  # noqa: E402
from plugins_host import _digest_thu_muc  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

dest = Path(STATE) / "packs" / "javis.tiktok-shop-chat"
shutil.copytree(PACK, dest)
packs.LEDGER.write_text(json.dumps({"javis.tiktok-shop-chat": {"enabled": True, "code_digest": _digest_thu_muc(dest)}}))
packs.invalidate()
channels.reload_registry()

# ---- 1. load ---------------------------------------------------------------------------------------------------------
s = channels.spec("tiktok_shop")
m = channels.module("tiktok_shop")
check("1. pack channel loaded", s is not None and s.pack == "javis.tiktok-shop-chat", channels.ids())
ui = {k["id"]: k for k in channels.cho_giao_dien()}.get("tiktok_shop") or {}
check("1. logo survives the SVG filter", "<rect" in (ui.get("logo_svg") or ""))
tf = ui.get("token_form") or {}
check("1. declared form", [f["key"] for f in tf.get("fields") or []] == ["app_key", "app_secret", "service_id", "shop_id"],
      tf)
check("1. only the App key goes into the webhook-info query", tf.get("webhook_params") == {"app_key": "app_key"},
      tf.get("webhook_params"))

# ---- 2. signing and the form's info box ------------------------------------------------------------------------------
want = hmac.new(b"sec", b"sec/p/x" + b"a1b2" + b"{}" + b"sec", hashlib.sha256).hexdigest()
check("2. signature: secret + path + sorted pairs (no sign, no access_token) + body + secret",
      m.sign("sec", "/p/x", {"b": "2", "a": "1", "sign": "zz", "access_token": "t"}, b"{}") == want)
c = TestClient(main.app, base_url="https://javis.example.com")
r = c.get("/channels/webhook-info", params={"channel": "tiktok_shop", "app_key": APP_KEY})
j = r.json()
check("2. info box: redirect address and authorization link", r.status_code == 200
      and j.get("webhook_url") == "https://javis.example.com/ext/tiktok-shop-inbox/callback"
      and any(x["value"].endswith("/ext/tiktok-shop-inbox/authorize?app_key=" + APP_KEY) for x in j.get("extra") or []),
      j)

# ---- 3. authorization ------------------------------------------------------------------------------------------------
r = c.post("/ext/tiktok-shop-inbox/shops", data={"app_key": APP_KEY, "app_secret": APP_SECRET, "service_id": SERVICE_ID})
check("3. Load shops before any authorization says what to do", r.status_code == 400 and "Authorization" in r.text
      or "cấp quyền" in r.text, r.text)
disk = (Path(STATE) / "plugin-data" / "tiktok-shop-inbox" / "credentials.json").read_text()
check("3. the app secret is stored, never in clear", APP_SECRET not in disk and APP_KEY in disk, disk[:200])
r = c.get("/ext/tiktok-shop-inbox/authorize", params={"app_key": APP_KEY}, follow_redirects=False)
loc = r.headers.get("location", "")
check("3. the authorize link sends the owner to TikTok Shop with the service id and a state",
      r.status_code == 302 and loc.startswith(BASE + "/open/authorize?service_id=" + SERVICE_ID) and "state=" in loc, loc)
state = parse_qs(urlparse(loc).query).get("state", [""])[0]
r = c.get("/ext/tiktok-shop-inbox/callback", params={"code": "CODE123", "state": "forged"})
check("3. the callback refuses a state Javis did not make", r.status_code == 200 and "Shop Demo" not in r.text, r.text[:200])
r = c.get("/ext/tiktok-shop-inbox/callback", params={"code": "CODE123", "state": state})
check("3. the callback exchanges the code and names the shop", r.status_code == 200 and "Shop Demo VN" in r.text,
      r.text[:300])
r = c.get("/ext/tiktok-shop-inbox/callback", params={"code": "CODE123", "state": state})
check("3. a state works once", "Shop Demo VN" not in r.text)
disk = (Path(STATE) / "plugin-data" / "tiktok-shop-inbox" / "credentials.json").read_text()
check("3. tokens are stored encrypted", "atok1" not in disk and "rtokatok1" not in disk and CIPHER in disk)
r = c.post("/ext/tiktok-shop-inbox/shops", data={"app_key": APP_KEY})
check("3. Load shops now lists the shop (the saved secret is reused)", r.status_code == 200
      and r.json().get("shops") == [{"id": SHOP_ID, "name": "Shop Demo VN (VN)", "network": "tiktok_shop"}], r.text)

# ---- 4. account ------------------------------------------------------------------------------------------------------
tok = json.dumps({"app_key": APP_KEY, "app_secret": APP_SECRET, "service_id": SERVICE_ID, "shop_id": SHOP_ID})
r = c.post("/channels/accounts", data={"channel": "tiktok_shop", "token": tok, "label": "TikTok Shop"})
j = r.json()
check("4. account created", r.status_code == 200 and j.get("ok"), r.text)
acc_id = j.get("id", "")
stored = channel_accounts.get_token(acc_id)
check("4. the account holds no secret", json.loads(stored) == {"app_key": APP_KEY, "shop_id": SHOP_ID}, stored)
check("4. public meta: network and shop name", ((j.get("account") or {}).get("meta") or {}).get("network") == "tiktok_shop"
      and j["account"]["meta"].get("shop_name") == "Shop Demo VN", j.get("account"))
check("4. no request ever carried a wrong signature so far", DB["bad_sign"] == 0, DB["bad_sign"])


# ---- 5. poller -------------------------------------------------------------------------------------------------------
async def scenario():
    import httpx
    answers, events = [], []

    async def answer(text, meta, progress):
        answers.append((text, dict(meta)))
        return {"text": "Dạ shop còn hàng ạ", "files": []}

    async def event(kind, payload):
        events.append((kind, dict(payload)))

    async def settle(b):
        for _ in range(50):
            live = [t for t in b._current.values() if t and not t.done()]
            if not live:
                return
            await asyncio.gather(*live, return_exceptions=True)

    stored_tok = channel_accounts.get_token(acc_id)
    bot = lambda: m.TikTokShopBot(stored_tok, "", answer, event_fn=event, giau_trang_thai=True, account_id=acc_id,
                                  download_dir=lambda chat: Path(STATE) / "dl")
    add_msg("cv1", "BUYER", "TEXT", {"content": "tin cũ"})
    b = bot()
    async with httpx.AsyncClient() as cl:
        n = await b.poll_once(cl)
        check("5. first look is history", n == 0 and not answers)
        add_msg("cv1", "BUYER", "TEXT", {"content": "Áo này còn size M không?"})
        n = await b.poll_once(cl)
        await settle(b)
        check("5. a buyer's text is answered once", n == 1 and [a[0] for a in answers] == ["Áo này còn size M không?"],
              answers)
        mt = answers[0][1] if answers else {}
        check("5. the turn carries chat, buyer and network", mt.get("chat_id") == "cv1" and mt.get("network") ==
              "tiktok_shop" and mt.get("user_name") == "Linh" and mt.get("user_id") == "u-cv1", mt)
        check("5. the reply went out as a TEXT message", DB["sent"] and DB["sent"][-1][1] == {
            "type": "TEXT", "content": json.dumps({"content": "Dạ shop còn hàng ạ"}, ensure_ascii=False)}, DB["sent"])
        await b.poll_once(cl)
        check("5. Javis's own reply is neither answered nor staff", len(answers) == 1 and not events, (answers, events))
        add_msg("cv1", "BUYER", "PRODUCT_CARD", {"product_id": "1729"})
        add_msg("cv1", "SYSTEM", "NOTIFICATION", {"content": "hệ thống"})
        await b.poll_once(cl)
        await settle(b)
        check("5. a product card becomes context, a system notice is ignored", len(answers) == 2
              and "1729" in answers[-1][0], answers[-1:])
        add_msg("cv1", "CUSTOMER_SERVICE", "TEXT", {"content": "Em check kho chị nhé"})
        await b.poll_once(cl)
        check("5. a staff reply goes to the inbox as staff", events and events[-1][0] == "staff_sent"
              and events[-1][1]["text"] == "Em check kho chị nhé", events)
        b.stop()
        b2 = bot()
        n = await b2.poll_once(cl)
        check("5. a restart answers nothing again", n == 0)
        # The access token is about to run out: the next call refreshes it first and stores the new pair.
        def expire_soon():
            d = m._load()
            d["shops"][f"{APP_KEY}:{SHOP_ID}"]["access_expires"] = time.time() + 60
            m._save(d)
        expire_soon()
        b2._creds = None
        add_msg("cv2", "BUYER", "TEXT", {"content": "Ship Hà Nội mấy ngày?"}, nick="Nam")
        n = await b2.poll_once(cl)
        await settle(b2)
        check("5. a new chat is answered", n == 1 and answers[-1][0] == "Ship Hà Nội mấy ngày?", answers[-1:])
        check("5. an expiring token was refreshed and stored", DB["refreshes"] == 1
              and m.shop_creds(APP_KEY, SHOP_ID)["access_token"] == b2._creds["access_token"] != "atok1",
              (DB["refreshes"], b2._creds.get("access_token")))
        # Two callers find the token near its end at once: one refresh, the other uses its tokens.
        expire_soon()
        c1, c2 = m.shop_creds(APP_KEY, SHOP_ID), m.shop_creds(APP_KEY, SHOP_ID)
        await asyncio.gather(m.refresh(cl, c1), m.refresh(cl, c2))
        check("5. two refreshes at once spend the refresh token once", DB["refreshes"] == 2
              and c1["access_token"] == c2["access_token"], (DB["refreshes"], c1["access_token"], c2["access_token"]))
        b2.stop()

    tk = {"id": acc_id, "token": stored_tok}
    ok, err = await m.gui(tk, "cv2", "**Dạ** 2 đến 3 ngày ạ")
    check("6. gui sends plain text", ok and json.loads(DB["sent"][-1][1]["content"]) == {"content": "Dạ 2 đến 3 ngày ạ"},
          (ok, err))
    img = Path(STATE) / "a.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
    ok, err = await m.send_file(tk, "cv2", str(img))
    check("6. send_file uploads then sends an IMAGE", ok and DB["uploads"] == 1 and DB["sent"][-1][1]["type"] == "IMAGE"
          and json.loads(DB["sent"][-1][1]["content"])["url"] == "https://img/1.jpg", (ok, err))
    ok, err = await m.send_file(tk, "cv2", str(Path(STATE) / "x.pdf"))
    check("6. a document is refused before anything is sent", not ok)
    for t in list(DB["tokens"]):
        DB["revoked"].add(t)
    bad = bot()
    bad.start()
    for _ in range(40):
        await asyncio.sleep(0.05)
        if bad.status == "error":
            break
    check("6. a revoked token puts the bot in error without leaking it", bad.status == "error"
          and "atok" not in bad.last_error and APP_SECRET not in bad.last_error, (bad.status, bad.last_error))
    bad.stop()


asyncio.run(scenario())
check("6. every request was correctly signed", DB["bad_sign"] == 0, DB["bad_sign"])
check("6. secrets are redacted", "SECRET" not in m._redact("x?app_secret=appsecretSECRET&access_token=zz"))
srv.shutdown()
print()
print("FAILED: " + ", ".join(fails) if fails else "all ok")
raise SystemExit(1 if fails else 0)
