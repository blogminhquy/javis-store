"""TikTok Shop inbox channel: buyers' chats with one TikTok Shop land in the Javis inbox, and a Javis bot answers them,
straight through TikTok Shop's Partner API (customer service), with no third party in between.

What the shop needs: an app on TikTok Shop Partner Center with the Customer Service scope approved by TikTok Shop, and
the shop's owner authorizing that app once. Javis then holds the shop's tokens (encrypted with Javis's own key) and
refreshes them by itself. One authorized shop is one channel account.

How messages arrive: Javis ASKS TikTok Shop every few seconds for the shop's conversations and reads the new messages of
each chat whose latest message changed. TikTok Shop's webhooks need a public https address and a partner app subscribed
to them; polling needs neither.

What is sent where: only to TikTok Shop's own hosts (open-api.tiktokglobalshop.com for the API, auth.tiktok-shops.com
for tokens, services.tiktokshop.com for the owner's authorization page). The app secret and the tokens never go into a
log or an error message.

API used (TikTok Shop Partner API, request signing and OAuth as in TikTok Shop's docs and SDKs):
  GET  /authorization/202309/shops                                    the shops an authorization covers (shop cipher)
  GET  /customer_service/202309/conversations?page_size=              the shop's chats with buyers
  GET  /customer_service/202309/conversations/{id}/messages?page_size=&sort_order=DESC&sort_field=create_time
  POST /customer_service/202309/conversations/{id}/messages {type: TEXT, content: "{\"content\": ...}"}
  POST /customer_service/202309/images/upload (multipart "data") then a message of type IMAGE
  GET  auth.tiktok-shops.com/api/v2/token/get | token/refresh
Signing: sign = hex HMAC-SHA256(app_secret, app_secret + path + sorted key+value of the query without `sign` and
`access_token` + JSON body (not a multipart one) + app_secret); the access token goes in the `x-tts-access-token` header.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote

import httpx

import localefmt
from bot_gateway import HangLuot, parse_chat_ids, ten_tool, with_trace
from channels import KenhSpec

CHANNEL = "tiktok_shop"
NETWORK = "tiktok_shop"
PLUGIN_SLUG = "tiktok-shop-inbox"
CALLBACK_PATH = "/ext/" + PLUGIN_SLUG + "/callback"
AUTHORIZE_PATH = "/ext/" + PLUGIN_SLUG + "/authorize"

POLL_DEFAULT = 15
POLL_MIN, POLL_MAX = 10, 120
MAX_CHATS_PER_POLL = 15
MAX_SEEN = 3000
MAX_MARKS = 600
MAX_TEXT = 2000             # TikTok Shop: at most 2000 characters per TEXT message
MAX_IMAGE_MB = 10
MAX_DOWNLOAD_MB = 20
FIRST_SIGHT_S = 600         # a chat first seen after the start: messages younger than this are new
REFRESH_MARGIN_S = 1800     # refresh the access token this long before it runs out
STATE_TTL_S = 1800          # an authorization link is good for this long
SENT_MEMORY_S = 900

_TIKTOK = ('d="M12.53.02C13.84 0 15.14.01 16.44 0c.08 1.53.63 3.09 1.75 4.17 1.12 1.11 2.7 1.62 4.24 1.79v4.03c-1.44'
           '-.05-2.89-.35-4.2-.97-.57-.26-1.1-.59-1.62-.93-.01 2.92.01 5.84-.02 8.75-.08 1.4-.54 2.79-1.35 3.94-1.31 1.92'
           '-3.58 3.17-5.91 3.21-1.43.08-2.86-.31-4.08-1.03-2.02-1.19-3.44-3.37-3.65-5.71-.02-.5-.03-1-.01-1.49.18-1.9 1.12'
           '-3.72 2.58-4.96 1.66-1.44 3.98-2.13 6.15-1.72.02 1.48-.04 2.96-.04 4.44-.99-.32-2.15-.23-3.02.37-.63.41-1.11'
           ' 1.04-1.36 1.75-.21.51-.15 1.07-.14 1.61.24 1.64 1.82 3.02 3.5 2.87 1.12-.01 2.19-.66 2.77-1.61.19-.33.4-.67.41'
           '-1.06.1-1.79.06-3.57.07-5.36.01-4.03-.01-8.05.02-12.07z"')
_LOGO = ('<rect width="24" height="24" rx="5.5" fill="#000"/>'
         f'<g transform="translate(4.11 4.21) scale(0.62)"><path fill="#25F4EE" {_TIKTOK}/></g>'
         f'<g transform="translate(5.01 4.91) scale(0.62)"><path fill="#FE2C55" {_TIKTOK}/></g>'
         f'<g transform="translate(4.56 4.56) scale(0.62)"><path fill="#fff" {_TIKTOK}/></g>')

SPEC = KenhSpec(
    id=CHANNEL, nhan="TikTok Shop", kind="bot", mau="#000000",
    lay_token=("Cần một app trên TikTok Shop Partner Center đã được duyệt quyền Customer Service. Dán App key, App secret "
               "và Service ID, dán địa chỉ chuyển hướng bên dưới vào cài đặt app, mở Link cấp quyền để chủ shop đồng ý, "
               "rồi bấm Tải shop."),
    tom_tat=("Chat của người mua với shop TikTok Shop, nối thẳng qua API của TikTok Shop. Cần app Partner Center được "
             "duyệt quyền chăm sóc khách."),
    nang_luc={"nhom": False, "gui_chu": True, "gui_file": True},
    en={
        "lay_token": ("Needs an app on TikTok Shop Partner Center with the Customer Service scope approved. Paste its App "
                      "key, App secret and Service ID, put the redirect address below in the app's settings, open the "
                      "Authorization link so the shop owner agrees, then press Load shops."),
        "tom_tat": ("Buyers' chats with a TikTok Shop, straight through TikTok Shop's API. Needs a Partner Center app "
                    "approved for customer service."),
    },
    logo_svg=_LOGO,
)

# The form shows the redirect address and the authorization link through the webhook-info box, so the module declares
# a webhook path: here it is the OAuth redirect TikTok Shop sends the owner back to, not a message webhook.
WEBHOOK_PATH = CALLBACK_PATH
MAX_ACCOUNTS_PER_BOT = 50
PUBLIC_META = ("network", "shop_name", "region")

TOKEN_FORM = {
    "fields": [
        {"key": "app_key", "type": "text", "required": True, "initial": "meta.app_key",
         "label": {"vi": "App key", "en": "App key"},
         "hint": {"vi": "TikTok Shop Partner Center, App & Service, app của bạn, Basic Information.",
                  "en": "TikTok Shop Partner Center, App & Service, your app, Basic Information."}},
        {"key": "app_secret", "type": "password",
         "label": {"vi": "App secret", "en": "App secret"},
         "hint": {"vi": "Cùng chỗ với App key. Javis mã hoá rồi mới lưu, không gửi đi đâu ngoài TikTok Shop.",
                  "en": "Next to the App key. Javis encrypts it before storing and sends it nowhere but TikTok Shop."}},
        {"key": "service_id", "type": "text",
         "label": {"vi": "Service ID", "en": "Service ID"},
         "hint": {"vi": "Cũng trong trang app trên Partner Center, dùng để tạo Link cấp quyền.",
                  "en": "Also on the app's page in Partner Center, used to build the Authorization link."}},
        {"key": "shop_id", "type": "select", "required": True, "initial": "external_id",
         "label": {"vi": "Shop", "en": "Shop"},
         "options": {"url": "/ext/" + PLUGIN_SLUG + "/shops", "from": ["app_key", "app_secret", "service_id"],
                     "list": "shops", "value": "id", "label": "{name}", "network": "network", "auto_single": True,
                     "button": {"vi": "Tải shop", "en": "Load shops"},
                     "empty": {"vi": "Cấp quyền rồi bấm Tải shop", "en": "Authorize, then press Load shops"}}},
    ],
    "webhook_params": {"app_key": "app_key"},
}

_HOSTS = {"api": "https://open-api.tiktokglobalshop.com", "auth": "https://auth.tiktok-shops.com",
          "authorize": "https://services.tiktokshop.com"}
_HOST_ENV = {"api": "JAVIS_TTS_API", "auth": "JAVIS_TTS_AUTH", "authorize": "JAVIS_TTS_AUTHORIZE"}


def _host(kind: str) -> str:
    """TikTok Shop's host, or a loopback fake for tests: never any other host."""
    o = str(os.environ.get(_HOST_ENV[kind]) or "").strip().rstrip("/")
    if o and re.match(r"^http://(127\.0\.0\.1|localhost)(:\d+)?$", o):
        return o
    return _HOSTS[kind]


# ---- The credential store (plugin data, secrets encrypted) ------------------------------------------------------------
_LOCK = threading.Lock()


def _data_dir() -> Path:
    import config
    d = Path(config.STATE_DIR) / "plugin-data" / PLUGIN_SLUG
    d.mkdir(parents=True, exist_ok=True)
    return d


def _store_file() -> Path:
    return _data_dir() / "credentials.json"


def _load() -> dict:
    try:
        d = json.loads(_store_file().read_text(encoding="utf-8"))
        if isinstance(d, dict):
            return {"apps": d.get("apps") or {}, "shops": d.get("shops") or {}, "states": d.get("states") or {}}
    except (OSError, ValueError):
        pass
    return {"apps": {}, "shops": {}, "states": {}}


def _save(d: dict) -> None:
    f = _store_file()
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, f)


def _enc(v: str) -> str:
    import secrets_store
    return secrets_store.encrypt(v) if v else ""


def _dec(v: str) -> str:
    import secrets_store
    return secrets_store.decrypt(v) if v else ""


_KEY = re.compile(r"^[A-Za-z0-9_.\-]{1,100}$")


def save_app(app_key: str, app_secret: str = "", service_id: str = "") -> None:
    """Remember an app (the secret encrypted). An empty secret or service id keeps the saved one."""
    if not _KEY.match(app_key or ""):
        raise ValueError("bad app key")
    with _LOCK:
        d = _load()
        a = d["apps"].get(app_key) or {}
        if app_secret:
            a["app_secret"] = _enc(app_secret)
        if service_id:
            a["service_id"] = service_id
        d["apps"][app_key] = a
        _save(d)


def app_of(app_key: str) -> dict:
    a = _load()["apps"].get(app_key or "") or {}
    return {"app_key": app_key, "app_secret": _dec(a.get("app_secret", "")), "service_id": a.get("service_id", "")}


def shops_of(app_key: str) -> list:
    return [{"id": s["shop_id"], "name": s.get("shop_name") or s["shop_id"], "region": s.get("region", ""),
             "network": NETWORK}
            for s in _load()["shops"].values() if s.get("app_key") == app_key]


def shop_creds(app_key: str, shop_id: str) -> dict:
    s = _load()["shops"].get(f"{app_key}:{shop_id}")
    if not s:
        return {}
    a = app_of(app_key)
    return {**s, "app_secret": a["app_secret"], "access_token": _dec(s.get("access_token", "")),
            "refresh_token": _dec(s.get("refresh_token", ""))}


def _store_tokens(app_key: str, shop: dict, tok: dict) -> None:
    with _LOCK:
        d = _load()
        key = f"{app_key}:{shop['shop_id']}"
        old = d["shops"].get(key) or {}
        d["shops"][key] = {**old, **{k: v for k, v in shop.items() if k not in ("access_token", "refresh_token")},
                           "app_key": app_key, "access_token": _enc(tok["access_token"]),
                           "refresh_token": _enc(tok["refresh_token"]), "access_expires": tok["access_expires"],
                           "refresh_expires": tok["refresh_expires"]}
        _save(d)


def new_state(app_key: str) -> str:
    """A one-use nonce that ties the owner's authorization back to this app (checked by the callback)."""
    st = secrets.token_urlsafe(24)
    now = time.time()
    with _LOCK:
        d = _load()
        d["states"] = {k: v for k, v in d["states"].items() if now - float(v.get("ts") or 0) < STATE_TTL_S}
        d["states"][st] = {"app_key": app_key, "ts": now}
        _save(d)
    return st


def take_state(st: str) -> str:
    """The app key of a fresh, unused nonce ("" otherwise). The nonce is spent either way."""
    with _LOCK:
        d = _load()
        v = d["states"].pop(str(st or ""), None)
        _save(d)
    if not v or time.time() - float(v.get("ts") or 0) > STATE_TTL_S:
        return ""
    return str(v.get("app_key") or "")


def authorize_url(app_key: str, state: str) -> str:
    a = app_of(app_key)
    return f"{_host('authorize')}/open/authorize?service_id={quote(a['service_id'], safe='')}&state={quote(state)}"


# ---- HTTP -------------------------------------------------------------------------------------------------------------
class TikTokShopError(Exception):
    def __init__(self, message: str, code: int = 0, auth: bool = False):
        super().__init__(message)
        self.code = code
        self.auth = auth


# Codes TikTok Shop answers for a token or an authorization that no longer works (expired, revoked, scope missing).
_AUTH_CODES = {105001, 105002, 105003, 105004, 105005, 106001, 106002, 36009004}


def sign(app_secret: str, path: str, query: dict, body: bytes = b"") -> str:
    s = app_secret + path + "".join(f"{k}{query[k]}" for k in sorted(query) if k not in ("sign", "access_token"))
    s += body.decode("utf-8") if body else ""
    s += app_secret
    return hmac.new(app_secret.encode("utf-8"), s.encode("utf-8"), hashlib.sha256).hexdigest()


def _redact(text, *secret_values) -> str:
    t = str(text or "")
    for v in secret_values:
        if v:
            t = t.replace(v, "***")
    return re.sub(r"(app_secret|access_token|refresh_token|auth_code)=[^&\s\"']+", r"\1=***", t)


def _expiry(v, now: float) -> float:
    """TikTok Shop gives an expiry as a unix time; a small number is read as seconds from now."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return now + 3600
    return v if v > 1e9 else now + v


async def _token(client, app_key: str, app_secret: str, endpoint: str, extra: dict) -> dict:
    q = {"app_key": app_key, "app_secret": app_secret, **extra}
    try:
        r = await client.get(f"{_host('auth')}/api/v2/token/{endpoint}", params=q, follow_redirects=False)
        env = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise TikTokShopError(localefmt.chu(f"Không lấy được token TikTok Shop: {type(e).__name__}",
                                            f"Could not get a TikTok Shop token: {type(e).__name__}")) from None
    if not isinstance(env, dict) or env.get("code") != 0 or not isinstance(env.get("data"), dict):
        why = (env or {}).get("message") if isinstance(env, dict) else ""
        raise TikTokShopError(_redact(localefmt.chu(f"TikTok Shop từ chối cấp token ({why or r.status_code})",
                                                    f"TikTok Shop refused the token ({why or r.status_code})"),
                                      app_secret, *extra.values()), int((env or {}).get("code") or 0), True)
    d = env["data"]
    if not d.get("access_token") or not d.get("refresh_token"):
        raise TikTokShopError(localefmt.chu("TikTok Shop trả token thiếu", "TikTok Shop returned an incomplete token"))
    now = time.time()
    return {"access_token": d["access_token"], "refresh_token": d["refresh_token"],
            "access_expires": _expiry(d.get("access_token_expire_in"), now),
            "refresh_expires": _expiry(d.get("refresh_token_expire_in"), now),
            "seller_name": str(d.get("seller_name") or "")}


async def call(client, creds: dict, method: str, path: str, params=None, body=None, files=None, shop: bool = True):
    """One signed call. Refreshes the access token first when it is about to run out. Returns `data`."""
    if creds.get("access_expires") and float(creds["access_expires"]) - time.time() < REFRESH_MARGIN_S:
        await refresh(client, creds)
    q = {k: str(v) for k, v in (params or {}).items() if v not in (None, "")}
    q["app_key"] = creds["app_key"]
    q["timestamp"] = str(int(time.time()))
    if shop and creds.get("cipher"):
        q["shop_cipher"] = creds["cipher"]
    raw = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8") if body is not None else b""
    q["sign"] = sign(creds["app_secret"], path, q, b"" if files else raw)
    headers = {"x-tts-access-token": creds["access_token"]}
    if raw:
        headers["Content-Type"] = "application/json"
    try:
        r = await client.request(method, _host("api") + path, params=q, content=raw or None, files=files,
                                 headers=headers, follow_redirects=False)
        env = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise TikTokShopError(localefmt.chu(f"Không gọi được TikTok Shop: {type(e).__name__}",
                                            f"Could not reach TikTok Shop: {type(e).__name__}")) from None
    code = int((env or {}).get("code") or 0) if isinstance(env, dict) else -1
    if r.status_code >= 400 or code != 0:
        why = str((env or {}).get("message") or "") if isinstance(env, dict) else ""
        auth = r.status_code == 401 or code in _AUTH_CODES
        raise TikTokShopError(_redact(localefmt.chu(f"TikTok Shop từ chối ({why or 'HTTP ' + str(r.status_code)})",
                                                    f"TikTok Shop refused ({why or 'HTTP ' + str(r.status_code)})"),
                                      creds.get("app_secret"), creds.get("access_token")), code, auth)
    return env.get("data") or {}


_REFRESH_LOCKS: dict = {}


async def refresh(client, creds: dict) -> None:
    """New tokens for the shop. One refresh at a time per shop: the poller and an inbox reply can both find the token
    near its end, and a second refresh would spend the refresh token the first one just replaced."""
    key = (id(asyncio.get_running_loop()), creds["app_key"], creds.get("shop_id", ""))
    lock = _REFRESH_LOCKS.setdefault(key, asyncio.Lock())
    async with lock:
        if creds.get("shop_id"):
            now = shop_creds(creds["app_key"], creds["shop_id"])
            if now and float(now.get("access_expires") or 0) - time.time() >= REFRESH_MARGIN_S:
                creds.update({k: now[k] for k in ("access_token", "refresh_token", "access_expires",
                                                  "refresh_expires")})
                return                          # another caller already refreshed: use its tokens
        tok = await _token(client, creds["app_key"], creds["app_secret"], "refresh",
                           {"refresh_token": creds["refresh_token"], "grant_type": "refresh_token"})
        creds.update(tok)
        _store_tokens(creds["app_key"], {k: creds[k] for k in ("shop_id", "shop_name", "region", "cipher")
                                         if k in creds}, tok)


async def complete_authorization(app_key: str, code: str) -> list:
    """The owner came back from TikTok Shop with `code`: get the tokens, list the shops they cover, store both."""
    a = app_of(app_key)
    if not a["app_secret"]:
        raise TikTokShopError(localefmt.chu("Chưa có App secret của app này", "This app's App secret is missing"))
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as c:
        tok = await _token(c, app_key, a["app_secret"], "get", {"auth_code": code, "grant_type": "authorized_code"})
        creds = {"app_key": app_key, "app_secret": a["app_secret"], **tok}
        data = await call(c, creds, "GET", "/authorization/202309/shops", shop=False)
    shops = []
    for s in data.get("shops") or []:
        if isinstance(s, dict) and s.get("id") and s.get("cipher"):
            shop = {"shop_id": str(s["id"]), "shop_name": str(s.get("name") or s["id"]),
                    "region": str(s.get("region") or ""), "cipher": str(s["cipher"])}
            _store_tokens(app_key, shop, tok)
            shops.append(shop)
    return shops


# ---- Credentials of a channel account ---------------------------------------------------------------------------------
def split_credentials(raw) -> dict:
    d = raw if isinstance(raw, dict) else {}
    if not d:
        try:
            v = json.loads(str(raw or "").strip() or "{}")
            d = v if isinstance(v, dict) else {}
        except ValueError:
            d = {}
    return {k: str(d.get(k) or "").strip() for k in ("app_key", "app_secret", "service_id", "shop_id")}


def prepare_token(new: str, old=None) -> dict:
    """The form's JSON -> {"app_key", "shop_id"}. The app secret goes to the encrypted credential store, not into the
    account; an edit cannot repoint the account to another shop."""
    cr = split_credentials(new)
    before = split_credentials(old) if old is not None else {}
    cr["app_key"] = cr["app_key"] or before.get("app_key", "")
    thieu = [n for n, k in (("App key", "app_key"), ("Shop", "shop_id")) if not cr[k]]
    if thieu:
        return {"ok": False, "code": "missing_fields",
                "error": localefmt.chu("Còn thiếu: " + ", ".join(thieu), "Missing: " + ", ".join(thieu))}
    if not _KEY.match(cr["app_key"]) or not _KEY.match(cr["shop_id"]):
        return {"ok": False, "code": "invalid_credentials",
                "error": localefmt.chu("App key hoặc shop không hợp lệ.", "The App key or the shop is not valid.")}
    if before.get("shop_id") and before["shop_id"] != cr["shop_id"]:
        return {"ok": False, "code": "provider_identity_changed",
                "error": localefmt.chu("Tài khoản này là shop khác. Muốn nối shop mới thì thêm một tài khoản mới.",
                                       "This account is another shop. To connect a new shop, add a new account.")}
    if cr["app_secret"] or cr["service_id"]:
        save_app(cr["app_key"], cr["app_secret"], cr["service_id"])
    return {"ok": True, "token": json.dumps({"app_key": cr["app_key"], "shop_id": cr["shop_id"]}, sort_keys=True)}


async def verify_token(token: str) -> dict:
    cr = split_credentials(token)
    creds = shop_creds(cr["app_key"], cr["shop_id"])
    if not creds:
        return {"ok": False, "code": "not_authorized",
                "error": localefmt.chu("Shop này chưa được cấp quyền cho app. Mở Link cấp quyền rồi bấm Tải shop.",
                                       "This shop has not authorized the app. Open the Authorization link, then press "
                                       "Load shops.")}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0)) as c:
            await call(c, creds, "GET", "/customer_service/202309/conversations", {"page_size": 1})
    except TikTokShopError as e:
        return {"ok": False, "code": "invalid_credentials" if e.auth else "provider_unavailable",
                "error": str(e) + localefmt.chu(". App cần quyền Customer Service do TikTok Shop duyệt.",
                                                ". The app needs the Customer Service scope approved by TikTok Shop.")}
    return {"ok": True, "username": cr["shop_id"], "bot_name": creds.get("shop_name") or cr["shop_id"],
            "vao_duoc_nhom": False, "account_type": NETWORK, "network": NETWORK,
            "meta": {"network": NETWORK, "shop_name": creds.get("shop_name", ""), "region": creds.get("region", ""),
                     "app_key": cr["app_key"]}}


async def webhook_info(base: str, params: dict) -> dict:
    """What the form shows: the redirect address to paste into the app, and the owner's authorization link."""
    app_key = str((params or {}).get("app_key") or "").strip()
    extra = []
    if app_key and _KEY.match(app_key):
        extra.append({"label": localefmt.chu("Link cấp quyền (mở rồi đồng ý bằng tài khoản chủ shop)",
                                             "Authorization link (open it and agree as the shop owner)"),
                      "value": f"{base}{AUTHORIZE_PATH}?app_key={quote(app_key)}"})
    return {"webhook_url": base + CALLBACK_PATH, "https": base.startswith("https://"), "extra": extra,
            "warning": "" if app_key else localefmt.chu(
                "Dán địa chỉ trên vào Redirect URL của app trên Partner Center. Điền App key để thấy Link cấp quyền.",
                "Put the address above in the app's Redirect URL on Partner Center. Fill in the App key to see the "
                "Authorization link.")}


# ---- Settings ---------------------------------------------------------------------------------------------------------
SETTINGS = ({"key": "poll_seconds", "vi": "Hỏi TikTok Shop mỗi (giây)", "en": "Check TikTok Shop every (seconds)",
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


# ---- Message helpers --------------------------------------------------------------------------------------------------
def _seconds(v) -> float:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return 0.0
    return v / 1000.0 if v > 1e12 else v


def _content(m: dict) -> dict:
    c = m.get("content")
    if isinstance(c, dict):
        return c
    try:
        v = json.loads(str(c or "") or "{}")
        return v if isinstance(v, dict) else {"content": str(v)}
    except ValueError:
        return {"content": str(c or "")}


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


# What Javis sent through any transport or the inbox, so the poller does not take it for a staff reply: message ids
# from TikTok Shop's answers, and the texts for a while in case a listed id differs from the one the send returned.
_SENT: dict = {}
_SENT_TEXTS: dict = {}


def _remember_sent(chat: str, mid: str, text: str = "") -> None:
    now = time.time()
    if mid:
        _SENT[mid] = now
    if text:
        _SENT_TEXTS.setdefault(chat, []).append((text.strip(), now))
    if len(_SENT) > 5000:
        for k, ts in list(_SENT.items()):
            if now - ts > SENT_MEMORY_S:
                _SENT.pop(k, None)
    for k in list(_SENT_TEXTS):
        _SENT_TEXTS[k] = [(x, ts) for x, ts in _SENT_TEXTS[k] if now - ts < SENT_MEMORY_S]
        if not _SENT_TEXTS[k]:
            _SENT_TEXTS.pop(k, None)


def _was_sent_by_javis(chat: str, mid: str, text: str) -> bool:
    if mid and mid in _SENT:
        return True
    now = time.time()
    text = str(text or "").strip()
    return bool(text) and any(x == text and now - ts < SENT_MEMORY_S for x, ts in _SENT_TEXTS.get(chat, []))


# ---- Transport --------------------------------------------------------------------------------------------------------
class TikTokShopBot(HangLuot):
    """One shop, polled. Same contract as the core transports (start/stop/status/send_text/send_file)."""

    def __init__(self, token, chat_id, answer_fn, command_fn=None, callback_fn=None,
                 download_dir=None, commands=None, precheck_fn=None, event_fn=None,
                 giau_trang_thai=False, stt_fn=None, account_id="", **_ignored):
        cr = split_credentials(token)
        self.app_key, self.shop_id = cr["app_key"], cr["shop_id"]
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
        self.bot_id = self.shop_id
        self.bot_username = self.shop_id
        self.loi_danh_tinh = ""
        self.doc_moi_tin_nhom = False
        self.last_inbound = 0.0
        self._state = None
        self._creds = None

    def _creds_now(self) -> dict:
        if self._creds is None:
            self._creds = shop_creds(self.app_key, self.shop_id)
        if not self._creds:
            raise TikTokShopError(localefmt.chu("Shop chưa được cấp quyền cho app", "The shop has not authorized the app"),
                                  auth=True)
        return self._creds

    # ---- State ----------------------------------------------------------------------------------------------------
    def _state_file(self) -> Path:
        h = hashlib.sha1(f"{self.app_key}:{self.shop_id}".encode("utf-8")).hexdigest()[:16]
        return _data_dir() / f"state-{h}.json"

    def _load_state(self) -> dict:
        st = {"baseline": None, "marks": {}, "seen": []}
        try:
            d = json.loads(self._state_file().read_text(encoding="utf-8"))
            if isinstance(d, dict) and d.get("shop") == self.shop_id:
                st["baseline"] = float(d["baseline"]) if d.get("baseline") is not None else None
                st["marks"] = {str(k): str(v) for k, v in (d.get("marks") or {}).items()}
                st["seen"] = [str(x) for x in (d.get("seen") or [])][-MAX_SEEN:]
        except (OSError, ValueError, TypeError):
            pass
        st["seen_set"] = set(st["seen"])
        return st

    def _save_state(self) -> None:
        st = self._state
        if st is None:
            return
        st["marks"] = dict(list(st["marks"].items())[-MAX_MARKS:])
        st["seen"] = st["seen"][-MAX_SEEN:]
        st["seen_set"] = set(st["seen"])
        f = self._state_file()
        tmp = f.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps({"shop": self.shop_id, "baseline": st["baseline"], "marks": st["marks"],
                                       "seen": st["seen"]}), encoding="utf-8")
            os.replace(tmp, f)
        except OSError as e:
            print(f"[tiktok_shop] state not saved: {type(e).__name__}", file=sys.stderr)

    def _mark_seen(self, mid: str) -> None:
        if mid and mid not in self._state["seen_set"]:
            self._state["seen"].append(mid)
            self._state["seen_set"].add(mid)

    # ---- Polling --------------------------------------------------------------------------------------------------
    def _interval(self) -> int:
        try:
            import channel_accounts
            v = int(((channel_accounts.get_account(self.account_id) or {}).get("meta") or {}).get("poll_seconds")
                    or POLL_DEFAULT)
        except Exception:  # noqa: BLE001
            v = POLL_DEFAULT
        return max(POLL_MIN, min(POLL_MAX, v))

    async def poll_once(self, client) -> int:
        if self._state is None:
            self._state = self._load_state()
        st = self._state
        creds = self._creds_now()
        data = await call(client, creds, "GET", "/customer_service/202309/conversations", {"page_size": 20})
        convs = [c for c in (data.get("conversations") or []) if isinstance(c, dict) and c.get("id")]
        if st["baseline"] is None:
            st["baseline"] = time.time()
            for c in convs:
                st["marks"][str(c["id"])] = str((c.get("latest_message") or {}).get("id") or "")
            self._save_state()
            return 0
        handed, read = 0, 0
        for c in convs:
            if self._stop or read >= MAX_CHATS_PER_POLL:
                break
            cid = str(c["id"])
            latest = str((c.get("latest_message") or {}).get("id") or "")
            if not latest or st["marks"].get(cid) == latest:
                continue
            read += 1
            handed += await self._read_chat(client, creds, c)
            st["marks"][cid] = latest
        if read:
            self._save_state()
        return handed

    async def _read_chat(self, client, creds, conv: dict) -> int:
        st = self._state
        cid = str(conv["id"])
        known = cid in st["marks"]
        data = await call(client, creds, "GET", f"/customer_service/202309/conversations/{quote(cid, safe='')}/messages",
                          {"page_size": 20, "sort_order": "DESC", "sort_field": "create_time"})
        msgs = [m for m in (data.get("messages") or []) if isinstance(m, dict) and m.get("id")]
        msgs.sort(key=lambda m: (_seconds(m.get("create_time")), len(str(m["id"])), str(m["id"])))
        # The chat's latest message at the last look is history, and so is everything before it: cut there by id, so
        # a message written just before the first look is not answered whatever TikTok Shop's clock says.
        mark = st["marks"].get(cid) or ""
        at = next((i for i, m in enumerate(msgs) if str(m["id"]) == mark), -1) if mark else -1
        for m in msgs[:at + 1]:
            self._mark_seen(str(m["id"]))
        msgs = msgs[at + 1:]
        buyer = next((p for p in (conv.get("participants") or []) if isinstance(p, dict) and p.get("role") == "BUYER"),
                     {})
        floor = time.time() - FIRST_SIGHT_S if not known else 0.0
        handed = 0
        for m in msgs:
            mid = str(m["id"])
            if mid in st["seen_set"]:
                continue
            self._mark_seen(mid)
            if _seconds(m.get("create_time")) < max(floor, (st["baseline"] or 0) - 120):
                continue                    # history: before this account was polled
            role = str((m.get("sender") or {}).get("role") or "").upper()
            if role == "BUYER":
                text = await self._message_text(client, m, cid)
                if text:
                    handed += 1
                    await self._on_customer(client, cid, text, m, buyer)
            elif role in ("SHOP", "CUSTOMER_SERVICE") and not _was_sent_by_javis(
                    cid, mid, str(_content(m).get("content") or "")):
                await self._on_staff(cid, m, buyer)
        return handed

    async def _message_text(self, client, m: dict, chat: str) -> str:
        kind = str(m.get("type") or "").upper()
        c = _content(m)
        if kind == "TEXT":
            return str(c.get("content") or "").strip()
        if kind == "IMAGE" and str(c.get("url") or "").startswith("http"):
            try:
                path = await self._download(client, str(c["url"]), chat)
            except Exception as e:  # noqa: BLE001
                return f"[image: {type(e).__name__}]"
            return localefmt.chu(f"[Người dùng gửi ảnh qua TikTok Shop, đã tải về: {path}]",
                                 f"[The user sent an image on TikTok Shop, downloaded to: {path}]")
        if kind in ("PRODUCT_CARD", "BUYER_ENTER_FROM_PRODUCT"):
            return localefmt.chu(f"[Khách đang xem sản phẩm, mã {c.get('product_id', '')}]",
                                 f"[The customer is looking at product {c.get('product_id', '')}]")
        if kind in ("ORDER_CARD", "BUYER_ENTER_FROM_ORDER"):
            return localefmt.chu(f"[Khách hỏi về đơn hàng {c.get('order_id', '')}]",
                                 f"[The customer is asking about order {c.get('order_id', '')}]")
        if kind == "EMOTICONS":
            return localefmt.chu("[Khách gửi một biểu tượng cảm xúc]", "[The customer sent an emoticon]")
        if kind == "VIDEO":
            return localefmt.chu("[Khách gửi một video]", "[The customer sent a video]")
        return ""

    async def _download(self, client, url: str, chat: str) -> Path:
        r = await client.get(url, follow_redirects=True)
        r.raise_for_status()
        if len(r.content) > MAX_DOWNLOAD_MB * 1024 * 1024:
            raise ValueError("too large")
        mime = str(r.headers.get("content-type") or "").split(";")[0].strip().lower()
        ext = {"image/jpeg": ".jpg", "image/png": ".png", "image/gif": ".gif", "image/webp": ".webp"}.get(mime, ".jpg")
        ddir = self.download_dir(chat) if callable(self.download_dir) else self.download_dir
        d = Path(ddir) if ddir else _data_dir() / "inbox"
        d.mkdir(parents=True, exist_ok=True)
        dest = d / f"tiktokshop_{int(time.time() * 1000)}{ext}"
        dest.write_bytes(r.content)
        return dest

    async def _on_customer(self, client, chat: str, text: str, m: dict, buyer: dict):
        if self._stop or (self.chat_ids and chat not in self.chat_ids):
            return
        self.last_inbound = time.time()
        name = str((m.get("sender") or {}).get("nickname") or buyer.get("nickname") or "").strip()
        meta = {
            "platform": CHANNEL, "chat_id": chat, "chat_type": "private", "chat_title": name,
            "user_name": name, "username": "",
            "user_id": str(buyer.get("user_id") or (m.get("sender") or {}).get("im_user_id") or chat),
            "message_id": str(m.get("id") or ""), "bot_username": self.bot_username,
            "mentioned": False, "reply_to_bot": False, "network": NETWORK,
        }
        await self._dispatch(client, chat, text, meta)

    async def _on_staff(self, chat: str, m: dict, buyer: dict):
        if not self.event_fn or str(m.get("type") or "").upper() != "TEXT":
            return
        try:
            await self.event_fn("staff_sent", {
                "chat_id": chat, "account_id": self.account_id, "customer_name": str(buyer.get("nickname") or ""),
                "platform": CHANNEL, "text": str(_content(m).get("content") or "").strip(),
                "message_id": str(m.get("id") or ""), "files": [], "ts": _seconds(m.get("create_time")) or time.time()})
        except Exception as e:  # noqa: BLE001
            print(f"[tiktok_shop staff] {type(e).__name__}: {e}", file=sys.stderr)

    # ---- Sending --------------------------------------------------------------------------------------------------
    async def _send_text_with(self, client, chat, text):
        body = md_to_plain(text).strip()
        if not body:
            return True, ""
        try:
            creds = self._creds_now()
            for part in chunks(body):
                data = await call(client, creds, "POST",
                                  f"/customer_service/202309/conversations/{quote(str(chat), safe='')}/messages",
                                  body={"type": "TEXT", "content": json.dumps({"content": part}, ensure_ascii=False)})
                _remember_sent(str(chat), str(data.get("message_id") or ""), part)
        except TikTokShopError as e:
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
        """Images only: TikTok Shop chat takes images, videos and cards, not documents. `(ok, error)`."""
        p = Path(str(path or ""))
        if not chat:
            return False, localefmt.chu("thiếu cuộc chat để gửi", "no chat to send to")
        if not p.is_file():
            return False, localefmt.chu(f"không thấy file {p.name}", f"file {p.name} not found")
        if p.suffix.lower() not in (".jpg", ".jpeg", ".png", ".gif", ".webp"):
            return False, localefmt.chu("TikTok Shop chỉ nhận ảnh trong chat", "TikTok Shop chat only takes images")
        if p.stat().st_size > MAX_IMAGE_MB * 1024 * 1024:
            return False, localefmt.chu(f"{p.name} quá {MAX_IMAGE_MB} MB", f"{p.name} is over {MAX_IMAGE_MB} MB")
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(90.0)) as c:
                if str(caption or "").strip():
                    ok, err = await self._send_text_with(c, chat, caption)
                    if not ok:
                        return False, err
                creds = self._creds_now()
                up = await call(c, creds, "POST", "/customer_service/202309/images/upload",
                                files={"data": (p.name, p.read_bytes())})
                content = {k: up.get(k) for k in ("url", "width", "height") if up.get(k) is not None}
                if not content.get("url"):
                    return False, localefmt.chu("TikTok Shop không trả địa chỉ ảnh", "TikTok Shop returned no image URL")
                data = await call(c, creds, "POST",
                                  f"/customer_service/202309/conversations/{quote(str(chat), safe='')}/messages",
                                  body={"type": "IMAGE", "content": json.dumps(content)})
                _remember_sent(str(chat), str(data.get("message_id") or ""))
        except TikTokShopError as e:
            return False, str(e)
        return True, ""

    # ---- One turn -------------------------------------------------------------------------------------------------
    async def _handle_turn(self, client, chat, text, meta=None):
        files, tools = [], []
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
            print(f"[tiktok_shop turn failed] {type(e).__name__}: {e}", file=sys.stderr)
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

    # ---- Lifecycle ------------------------------------------------------------------------------------------------
    async def _run(self):
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(30.0))
        failures = 0
        try:
            while not self._stop:
                try:
                    await self.poll_once(self._client)
                    self.status, self.last_error, self.loi_danh_tinh, failures = "polling", "", "", 0
                except TikTokShopError as e:
                    failures += 1
                    self.last_error = str(e)
                    self._creds = None          # read the store again: the owner may have authorized anew
                    if e.auth:
                        self.status = "error"
                        self.loi_danh_tinh = str(e)
                except asyncio.CancelledError:
                    raise
                except Exception as e:  # noqa: BLE001
                    failures += 1
                    self.last_error = f"{type(e).__name__}: {e}"
                    print(f"[tiktok_shop {self.shop_id}] {self.last_error}", file=sys.stderr)
                await asyncio.sleep(min(300, self._interval() * (2 ** min(failures, 5))) if failures
                                    else self._interval())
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


Transport = TikTokShopBot


async def gui(tk: dict, chat_id: str, text: str, chat_type: str = "private"):
    token = str(tk.get("token") or "").strip()
    if not token:
        return False, localefmt.chu("tài khoản TikTok Shop này chưa có thông tin đăng nhập",
                                    "this TikTok Shop account has no credentials yet")
    return await TikTokShopBot(token, "", None, giau_trang_thai=True, account_id=str(tk.get("id") or "")).send_text(
        chat_id, text)


async def send_file(tk: dict, chat_id: str, path: str, caption: str = "", chat_type: str = "private"):
    token = str(tk.get("token") or "").strip()
    if not token:
        return False, localefmt.chu("tài khoản TikTok Shop này chưa có thông tin đăng nhập",
                                    "this TikTok Shop account has no credentials yet")
    return await TikTokShopBot(token, "", None, giau_trang_thai=True, account_id=str(tk.get("id") or "")).send_file(
        path, caption, chat=chat_id)
