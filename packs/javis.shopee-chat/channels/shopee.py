"""Shopee inbox channel: buyers' chats with one Shopee shop land in the Javis inbox, and a Javis bot answers them,
straight through Shopee Open Platform v2 (SellerChat), with no third party in between.

What the shop needs: an app on Shopee Open Platform that Shopee has opened the SellerChat API to (Shopee only opens it to
apps it approves, on request), and the shop's owner authorizing that app once. Javis then holds the shop's tokens
(encrypted with Javis's own key) and refreshes them by itself: an access token lasts 4 hours, a refresh token 30 days
and is replaced at each refresh. One authorized shop is one channel account.

How messages arrive: Javis ASKS Shopee every few seconds for the shop's conversations and reads the new messages of each
chat whose latest message changed. Shopee's push needs a public https address registered on the app; polling needs
neither.

What is sent where: only to Shopee's own host (partner.shopeemobile.com). The partner key and the tokens never go into a
log or an error message.

API used (Shopee Open Platform v2, request signing and OAuth as in Shopee's docs and SDKs):
  GET  /api/v2/shop/auth_partner?partner_id=&timestamp=&sign=&redirect=      the owner's authorization page
  POST /api/v2/auth/token/get {code, shop_id, partner_id}                    first tokens
  POST /api/v2/auth/access_token/get {refresh_token, shop_id, partner_id}    new tokens (the refresh token rotates)
  GET  /api/v2/shop/get_shop_info                                            name and region
  GET  /api/v2/sellerchat/get_conversation_list?direction=older&type=all&page_size=
      (no next_timestamp_nano: "older" walks back from now, newest first; "latest" with no cursor walks forward from
      the start of the shop's history, so its first page is the OLDEST chats and a new one is never on it)
  GET  /api/v2/sellerchat/get_message?conversation_id=&page_size=
  POST /api/v2/sellerchat/send_message {to_id, message_type: text, content: {text}}
  POST /api/v2/sellerchat/upload_image (multipart "file") then a message of type image {image_url}
Signing: sign = hex HMAC-SHA256(partner_key, partner_id + path + timestamp [+ access_token + shop_id for a shop call]),
sent with partner_id, timestamp (and access_token, shop_id) in the query.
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

CHANNEL = "shopee"
NETWORK = "shopee"
PLUGIN_SLUG = "shopee-inbox"
CALLBACK_PATH = "/ext/" + PLUGIN_SLUG + "/callback"
AUTHORIZE_PATH = "/ext/" + PLUGIN_SLUG + "/authorize"

POLL_DEFAULT = 15
POLL_MIN, POLL_MAX = 10, 120
PAGE_SIZE = 25
# get_conversation_list without a cursor: "older" pages back from now (newest chats first), "latest" pages forward from
# the shop's first chat (oldest first). The poller needs the newest chats, so "older" (issue #2290, checked live on two
# shops on 2026-12-12).
CONV_DIRECTION = "older"
MAX_CHATS_PER_POLL = 15
MAX_SEEN = 3000
MAX_MARKS = 600
MAX_TEXT = 500              # kept short: Shopee chat bubbles are short, and a long answer is split
MAX_IMAGE_MB = 10
MAX_DOWNLOAD_MB = 20
FIRST_SIGHT_S = 600         # a chat first seen after the start: messages younger than this are new
REFRESH_MARGIN_S = 900      # refresh the access token (4 hours) this long before it runs out
STATE_TTL_S = 1800          # an authorization link is good for this long
SENT_MEMORY_S = 900

_SHOPEE = ('d="M15.9414 17.9633c.229-1.879-.981-3.077-4.1758-4.0969-1.548-.528-2.277-1.22-2.26-2.1719.065-1.056 1.048'
           '-1.825 2.352-1.85a5.2898 5.2898 0 0 1 2.8838.89c.116.072.197.06.263-.039.09-.145.315-.494.39-.62.051-.081.061'
           '-.187-.068-.281-.185-.1369-.704-.4149-.983-.5319a6.4697 6.4697 0 0 0-2.5118-.514c-1.909.008-3.4129 1.215-3.5389'
           ' 2.826-.082 1.1629.494 2.1078 1.73 2.8278.262.152 1.6799.716 2.2438.892 1.774.552 2.695 1.5419 2.478 2.6969-.197'
           ' 1.047-1.299 1.7239-2.818 1.7439-1.2039-.046-2.2878-.537-3.1278-1.19l-.141-.11c-.104-.08-.218-.075-.287.03-.05'
           '.077-.376.547-.458.67-.077.108-.035.168.045.234.35.293.817.613 1.134.775a6.7097 6.7097 0 0 0 2.8289.727 4.9048'
           ' 4.9048 0 0 0 2.0759-.354c1.095-.465 1.8029-1.394 1.9449-2.554zM11.9986 1.4009c-2.068 0-3.7539 1.95-3.8329'
           ' 4.3899h7.6657c-.08-2.44-1.765-4.3899-3.8328-4.3899zm7.8516 22.5981-.08.001-15.7843-.002c-1.074-.04-1.863-.91'
           '-1.971-1.991l-.01-.195L1.298 6.2858a.459.459 0 0 1 .45-.494h4.9748C6.8448 2.568 9.1607 0 11.9996 0c2.8388 0'
           ' 5.1537 2.5689 5.2757 5.7898h4.9678a.459.459 0 0 1 .458.483l-.773 15.5883-.007.131c-.094 1.094-.979 1.9769'
           '-2.0709 2.0059z"')
_LOGO = ('<rect width="24" height="24" rx="5.5" fill="#EE4D2D"/>'
         f'<g transform="translate(4.2 3.9) scale(0.65)"><path fill="#fff" {_SHOPEE}/></g>')

SPEC = KenhSpec(
    id=CHANNEL, nhan="Shopee", kind="bot", mau="#EE4D2D",
    lay_token=("Cần một app trên Shopee Open Platform đã được Shopee mở quyền SellerChat. Dán Partner ID và Partner key, "
               "đặt tên miền bên dưới làm Redirect URL Domain của app, mở Link cấp quyền để chủ shop đồng ý, rồi bấm "
               "Tải shop."),
    tom_tat=("Chat của người mua với shop Shopee, nối thẳng qua API của Shopee. Chỉ dùng được khi Shopee đã mở quyền "
             "SellerChat cho app."),
    nang_luc={"nhom": False, "gui_chu": True, "gui_file": True},
    en={
        "lay_token": ("Needs an app on Shopee Open Platform that Shopee has opened the SellerChat API to. Paste its "
                      "Partner ID and Partner key, set the domain below as the app's Redirect URL Domain, open the "
                      "Authorization link so the shop owner agrees, then press Load shops."),
        "tom_tat": ("Buyers' chats with a Shopee shop, straight through Shopee's API. Works only once Shopee has opened "
                    "the SellerChat API to the app."),
    },
    logo_svg=_LOGO,
)

# The form shows the redirect address and the authorization link through the webhook-info box, so the module declares
# a webhook path: here it is the OAuth redirect Shopee sends the owner back to, not a message webhook.
WEBHOOK_PATH = CALLBACK_PATH
MAX_ACCOUNTS_PER_BOT = 50
PUBLIC_META = ("network", "shop_name", "region")

TOKEN_FORM = {
    "fields": [
        {"key": "partner_id", "type": "text", "required": True, "initial": "meta.partner_id",
         "label": {"vi": "Partner ID", "en": "Partner ID"},
         "hint": {"vi": "Shopee Open Platform, App Management, app của bạn: Live Partner ID (một dãy số).",
                  "en": "Shopee Open Platform, App Management, your app: the Live Partner ID (a number)."}},
        {"key": "partner_key", "type": "password",
         "label": {"vi": "Partner key", "en": "Partner key"},
         "hint": {"vi": "Live Partner Key, cùng chỗ với Partner ID. Javis mã hoá rồi mới lưu, không gửi đi đâu ngoài "
                        "Shopee.",
                  "en": "The Live Partner Key, next to the Partner ID. Javis encrypts it before storing and sends it "
                        "nowhere but Shopee."}},
        {"key": "shop_id", "type": "select", "required": True, "initial": "external_id",
         "label": {"vi": "Shop", "en": "Shop"},
         "options": {"url": "/ext/" + PLUGIN_SLUG + "/shops", "from": ["partner_id", "partner_key"],
                     "list": "shops", "value": "id", "label": "{name}", "network": "network", "auto_single": True,
                     "button": {"vi": "Tải shop", "en": "Load shops"},
                     "empty": {"vi": "Cấp quyền rồi bấm Tải shop", "en": "Authorize, then press Load shops"}}},
    ],
    "webhook_params": {"partner_id": "partner_id"},
}

_HOST = "https://partner.shopeemobile.com"
_HOST_ENV = "JAVIS_SHOPEE_API"


def _host() -> str:
    """Shopee's host, or a loopback fake for tests: never any other host."""
    o = str(os.environ.get(_HOST_ENV) or "").strip().rstrip("/")
    if o and re.match(r"^http://(127\.0\.0\.1|localhost)(:\d+)?$", o):
        return o
    return _HOST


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


_ID = re.compile(r"^[0-9]{1,20}$")


def save_app(partner_id: str, partner_key: str = "") -> None:
    """Remember an app (the key encrypted). An empty key keeps the saved one."""
    if not _ID.match(partner_id or ""):
        raise ValueError("bad partner id")
    with _LOCK:
        d = _load()
        a = d["apps"].get(partner_id) or {}
        if partner_key:
            a["partner_key"] = _enc(partner_key)
        d["apps"][partner_id] = a
        _save(d)


def app_of(partner_id: str) -> dict:
    a = _load()["apps"].get(partner_id or "") or {}
    return {"partner_id": partner_id, "partner_key": _dec(a.get("partner_key", ""))}


def shops_of(partner_id: str) -> list:
    return [{"id": s["shop_id"], "name": s.get("shop_name") or s["shop_id"], "region": s.get("region", ""),
             "network": NETWORK}
            for s in _load()["shops"].values() if s.get("partner_id") == partner_id]


def shop_creds(partner_id: str, shop_id: str) -> dict:
    s = _load()["shops"].get(f"{partner_id}:{shop_id}")
    if not s:
        return {}
    return {**s, "partner_key": app_of(partner_id)["partner_key"], "access_token": _dec(s.get("access_token", "")),
            "refresh_token": _dec(s.get("refresh_token", ""))}


def _store_tokens(partner_id: str, shop: dict, tok: dict) -> None:
    with _LOCK:
        d = _load()
        key = f"{partner_id}:{shop['shop_id']}"
        old = d["shops"].get(key) or {}
        d["shops"][key] = {**old, **{k: v for k, v in shop.items() if k not in ("access_token", "refresh_token")},
                           "partner_id": partner_id, "access_token": _enc(tok["access_token"]),
                           "refresh_token": _enc(tok["refresh_token"]), "access_expires": tok["access_expires"],
                           "refresh_expires": tok["refresh_expires"]}
        _save(d)


def new_state(partner_id: str) -> str:
    """A one-use nonce that ties the owner's authorization back to this app (checked by the callback)."""
    st = secrets.token_urlsafe(24)
    now = time.time()
    with _LOCK:
        d = _load()
        d["states"] = {k: v for k, v in d["states"].items() if now - float(v.get("ts") or 0) < STATE_TTL_S}
        d["states"][st] = {"partner_id": partner_id, "ts": now}
        _save(d)
    return st


def take_state(st: str) -> str:
    """The partner id of a fresh, unused nonce ("" otherwise). The nonce is spent either way."""
    with _LOCK:
        d = _load()
        v = d["states"].pop(str(st or ""), None)
        _save(d)
    if not v or time.time() - float(v.get("ts") or 0) > STATE_TTL_S:
        return ""
    return str(v.get("partner_id") or "")


def sign(partner_key: str, partner_id: str, path: str, ts: int, access_token: str = "", shop_id: str = "") -> str:
    base = f"{partner_id}{path}{ts}{access_token}{shop_id}"
    return hmac.new(partner_key.encode("utf-8"), base.encode("utf-8"), hashlib.sha256).hexdigest()


def authorize_url(partner_id: str, redirect: str) -> str:
    """Shopee's authorization page for the app; Shopee sends the owner back to `redirect` with code and shop_id."""
    path = "/api/v2/shop/auth_partner"
    ts = int(time.time())
    s = sign(app_of(partner_id)["partner_key"], partner_id, path, ts)
    return f"{_host()}{path}?partner_id={partner_id}&timestamp={ts}&sign={s}&redirect={quote(redirect, safe='')}"


# ---- HTTP -------------------------------------------------------------------------------------------------------------
class ShopeeError(Exception):
    def __init__(self, message: str, code: str = "", auth: bool = False):
        super().__init__(message)
        self.code = code
        self.auth = auth


# Errors Shopee answers for a key, a token or an authorization that no longer works, or a missing permission.
_AUTH_ERRORS = {"error_auth", "error_permission", "invalid_access_token", "invalid_acceess_token", "error_sign",
                "invalid_refresh_token", "error_invalid_token", "error_shop", "error_partner"}


def _is_auth(err: str) -> bool:
    e = str(err or "").lower()
    return e in _AUTH_ERRORS or "token" in e or "auth" in e or "permission" in e


def _redact(text, *secret_values) -> str:
    t = str(text or "")
    for v in secret_values:
        if v:
            t = t.replace(v, "***")
    return re.sub(r"(partner_key|access_token|refresh_token|code|sign)=[^&\s\"']+", r"\1=***", t)


def _why(env, status: int) -> str:
    if isinstance(env, dict):
        e, m = str(env.get("error") or ""), str(env.get("message") or "")
        if e or m:
            return f"{e}: {m}" if e and m else (e or m)
    return f"HTTP {status}"


def _permission_hint(err: str) -> str:
    if str(err or "").lower() != "error_permission":
        return ""
    return localefmt.chu(". App chưa được Shopee mở quyền SellerChat: gửi yêu cầu cho Shopee Open Platform trước",
                         ". Shopee has not opened the SellerChat API to this app: ask Shopee Open Platform first")


async def _token(client, partner_id: str, partner_key: str, path: str, body: dict) -> dict:
    ts = int(time.time())
    q = {"partner_id": partner_id, "timestamp": ts, "sign": sign(partner_key, partner_id, path, ts)}
    try:
        r = await client.post(_host() + path, params=q, json=body, follow_redirects=False)
        env = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise ShopeeError(localefmt.chu(f"Không lấy được token Shopee: {type(e).__name__}",
                                        f"Could not get a Shopee token: {type(e).__name__}")) from None
    if not isinstance(env, dict) or env.get("error") or not env.get("access_token") or not env.get("refresh_token"):
        why = _why(env, r.status_code)
        raise ShopeeError(_redact(localefmt.chu(f"Shopee từ chối cấp token ({why})", f"Shopee refused the token ({why})"),
                                  partner_key, *[str(v) for v in body.values()]),
                          str((env or {}).get("error") or "") if isinstance(env, dict) else "", True)
    now = time.time()
    try:
        life = float(env.get("expire_in") or 14400)
    except (TypeError, ValueError):
        life = 14400.0
    return {"access_token": str(env["access_token"]), "refresh_token": str(env["refresh_token"]),
            "access_expires": now + life, "refresh_expires": now + 30 * 86400}


async def call(client, creds: dict, method: str, path: str, params=None, body=None, files=None):
    """One signed shop call. Refreshes the access token first when it is about to run out. Returns `response`."""
    if creds.get("access_expires") and float(creds["access_expires"]) - time.time() < REFRESH_MARGIN_S:
        await refresh(client, creds)
    ts = int(time.time())
    q = {k: str(v) for k, v in (params or {}).items() if v not in (None, "")}
    q.update({"partner_id": creds["partner_id"], "timestamp": str(ts), "access_token": creds["access_token"],
              "shop_id": creds["shop_id"],
              "sign": sign(creds["partner_key"], creds["partner_id"], path, ts, creds["access_token"],
                           creds["shop_id"])})
    try:
        if files:
            r = await client.request(method, _host() + path, params=q, files=files, follow_redirects=False)
        elif body is not None:
            r = await client.request(method, _host() + path, params=q, json=body, follow_redirects=False)
        else:
            r = await client.request(method, _host() + path, params=q, follow_redirects=False)
        env = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise ShopeeError(localefmt.chu(f"Không gọi được Shopee: {type(e).__name__}",
                                        f"Could not reach Shopee: {type(e).__name__}")) from None
    err = str(env.get("error") or "") if isinstance(env, dict) else "bad_response"
    if r.status_code >= 400 or err:
        why = _why(env, r.status_code)
        raise ShopeeError(_redact(localefmt.chu(f"Shopee từ chối ({why})", f"Shopee refused ({why})"),
                                  creds.get("partner_key"), creds.get("access_token")) + _permission_hint(err),
                          err, r.status_code in (401, 403) or _is_auth(err))
    resp = env.get("response")
    return resp if isinstance(resp, dict) else env


_REFRESH_LOCKS: dict = {}


async def refresh(client, creds: dict) -> None:
    """New tokens for the shop. One refresh at a time per shop: Shopee replaces the refresh token at each refresh, so a
    second refresh with the old one would fail and lock the shop out until the owner authorizes again."""
    key = (id(asyncio.get_running_loop()), creds["partner_id"], creds["shop_id"])
    lock = _REFRESH_LOCKS.setdefault(key, asyncio.Lock())
    async with lock:
        now = shop_creds(creds["partner_id"], creds["shop_id"])
        if now and float(now.get("access_expires") or 0) - time.time() >= REFRESH_MARGIN_S:
            creds.update({k: now[k] for k in ("access_token", "refresh_token", "access_expires", "refresh_expires")})
            return                              # another caller already refreshed: use its tokens
        rt = (now or {}).get("refresh_token") or creds["refresh_token"]
        tok = await _token(client, creds["partner_id"], creds["partner_key"], "/api/v2/auth/access_token/get",
                           {"refresh_token": rt, "shop_id": int(creds["shop_id"]), "partner_id": int(creds["partner_id"])})
        creds.update(tok)
        _store_tokens(creds["partner_id"], {k: creds[k] for k in ("shop_id", "shop_name", "region") if k in creds}, tok)


async def complete_authorization(partner_id: str, code: str, shop_id: str) -> dict:
    """The owner came back from Shopee with `code` for `shop_id`: get the tokens and the shop's name, store them."""
    a = app_of(partner_id)
    if not a["partner_key"]:
        raise ShopeeError(localefmt.chu("Chưa có Partner key của app này", "This app's Partner key is missing"))
    if not _ID.match(shop_id or ""):
        raise ShopeeError(localefmt.chu("Shopee không trả mã shop. Hãy cấp quyền bằng tài khoản shop, không phải tài "
                                        "khoản chính (main account).",
                                        "Shopee returned no shop id. Authorize with the shop's account, not a main "
                                        "account."))
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as c:
        tok = await _token(c, partner_id, a["partner_key"], "/api/v2/auth/token/get",
                           {"code": code, "shop_id": int(shop_id), "partner_id": int(partner_id)})
        creds = {"partner_id": partner_id, "partner_key": a["partner_key"], "shop_id": shop_id, **tok}
        try:
            info = await call(c, creds, "GET", "/api/v2/shop/get_shop_info")
        except ShopeeError:
            info = {}
    shop = {"shop_id": shop_id, "shop_name": str(info.get("shop_name") or shop_id), "region": str(info.get("region")
                                                                                                    or "")}
    _store_tokens(partner_id, shop, tok)
    return shop


# ---- Credentials of a channel account ---------------------------------------------------------------------------------
def split_credentials(raw) -> dict:
    d = raw if isinstance(raw, dict) else {}
    if not d:
        try:
            v = json.loads(str(raw or "").strip() or "{}")
            d = v if isinstance(v, dict) else {}
        except ValueError:
            d = {}
    return {k: str(d.get(k) or "").strip() for k in ("partner_id", "partner_key", "shop_id")}


def prepare_token(new: str, old=None) -> dict:
    """The form's JSON -> {"partner_id", "shop_id"}. The partner key goes to the encrypted credential store, not into
    the account; an edit cannot repoint the account to another shop."""
    cr = split_credentials(new)
    before = split_credentials(old) if old is not None else {}
    cr["partner_id"] = cr["partner_id"] or before.get("partner_id", "")
    thieu = [n for n, k in (("Partner ID", "partner_id"), ("Shop", "shop_id")) if not cr[k]]
    if thieu:
        return {"ok": False, "code": "missing_fields",
                "error": localefmt.chu("Còn thiếu: " + ", ".join(thieu), "Missing: " + ", ".join(thieu))}
    if not _ID.match(cr["partner_id"]) or not _ID.match(cr["shop_id"]):
        return {"ok": False, "code": "invalid_credentials",
                "error": localefmt.chu("Partner ID hoặc shop không hợp lệ (phải là dãy số).",
                                       "The Partner ID or the shop is not valid (it must be a number).")}
    if before.get("shop_id") and before["shop_id"] != cr["shop_id"]:
        return {"ok": False, "code": "provider_identity_changed",
                "error": localefmt.chu("Tài khoản này là shop khác. Muốn nối shop mới thì thêm một tài khoản mới.",
                                       "This account is another shop. To connect a new shop, add a new account.")}
    if cr["partner_key"]:
        save_app(cr["partner_id"], cr["partner_key"])
    return {"ok": True, "token": json.dumps({"partner_id": cr["partner_id"], "shop_id": cr["shop_id"]},
                                            sort_keys=True)}


async def verify_token(token: str) -> dict:
    cr = split_credentials(token)
    creds = shop_creds(cr["partner_id"], cr["shop_id"])
    if not creds:
        return {"ok": False, "code": "not_authorized",
                "error": localefmt.chu("Shop này chưa được cấp quyền cho app. Mở Link cấp quyền rồi bấm Tải shop.",
                                       "This shop has not authorized the app. Open the Authorization link, then press "
                                       "Load shops.")}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0)) as c:
            await call(c, creds, "GET", "/api/v2/sellerchat/get_conversation_list",
                       {"direction": CONV_DIRECTION, "type": "all", "page_size": 1})
    except ShopeeError as e:
        return {"ok": False, "code": "invalid_credentials" if e.auth else "provider_unavailable", "error": str(e)}
    return {"ok": True, "username": cr["shop_id"], "bot_name": creds.get("shop_name") or cr["shop_id"],
            "vao_duoc_nhom": False, "account_type": NETWORK, "network": NETWORK,
            "meta": {"network": NETWORK, "shop_name": creds.get("shop_name", ""), "region": creds.get("region", ""),
                     "partner_id": cr["partner_id"]}}


async def webhook_info(base: str, params: dict) -> dict:
    """What the form shows: the address (and so the domain) Shopee sends the owner back to, and the authorization
    link."""
    partner_id = str((params or {}).get("partner_id") or "").strip()
    host = re.sub(r"^https?://", "", base).split("/")[0]
    extra = [{"label": localefmt.chu("Redirect URL Domain (dán vào app trên Shopee Open Platform)",
                                     "Redirect URL Domain (put it in the app on Shopee Open Platform)"),
              "value": base}]
    if partner_id and _ID.match(partner_id):
        extra.append({"label": localefmt.chu("Link cấp quyền (mở rồi đăng nhập bằng tài khoản shop)",
                                             "Authorization link (open it and sign in with the shop's account)"),
                      "value": f"{base}{AUTHORIZE_PATH}?partner_id={partner_id}"})
    return {"webhook_url": base + CALLBACK_PATH, "https": base.startswith("https://"), "extra": extra,
            "warning": "" if partner_id else localefmt.chu(
                f"Đặt {host} làm Redirect URL Domain của app. Điền Partner ID để thấy Link cấp quyền.",
                f"Set {host} as the app's Redirect URL Domain. Fill in the Partner ID to see the Authorization link.")}


# ---- Settings ---------------------------------------------------------------------------------------------------------
SETTINGS = ({"key": "poll_seconds", "vi": "Hỏi Shopee mỗi (giây)", "en": "Check Shopee every (seconds)",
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
    if v > 1e17:
        return v / 1e9          # nanoseconds
    if v > 1e12:
        return v / 1000.0       # milliseconds
    return v


def _content(m: dict) -> dict:
    c = m.get("content")
    if isinstance(c, dict):
        return c
    try:
        v = json.loads(str(c or "") or "{}")
        return v if isinstance(v, dict) else {"text": str(v)}
    except ValueError:
        return {"text": str(c or "")}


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
# from Shopee's answers, and the texts for a while in case a listed id differs from the one the send returned.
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


def _automatic(m: dict) -> bool:
    """A shop-side message Shopee wrote by itself (auto-reply, FAQ, notices): not a person on staff."""
    src = str(m.get("source") or "").lower()
    return any(w in src for w in ("auto", "faq", "bot", "robot", "system"))


# ---- Transport --------------------------------------------------------------------------------------------------------
class ShopeeBot(HangLuot):
    """One shop, polled. Same contract as the core transports (start/stop/status/send_text/send_file).
    A chat id is the buyer's Shopee user id (`to_id`): Shopee sends a message to a buyer by that id."""

    def __init__(self, token, chat_id, answer_fn, command_fn=None, callback_fn=None,
                 download_dir=None, commands=None, precheck_fn=None, event_fn=None,
                 giau_trang_thai=False, stt_fn=None, account_id="", **_ignored):
        cr = split_credentials(token)
        self.partner_id, self.shop_id = cr["partner_id"], cr["shop_id"]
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
            self._creds = shop_creds(self.partner_id, self.shop_id)
        if not self._creds:
            raise ShopeeError(localefmt.chu("Shop chưa được cấp quyền cho app", "The shop has not authorized the app"),
                              auth=True)
        return self._creds

    # ---- State ----------------------------------------------------------------------------------------------------
    def _state_file(self) -> Path:
        h = hashlib.sha1(f"{self.partner_id}:{self.shop_id}".encode("utf-8")).hexdigest()[:16]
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
            print(f"[shopee] state not saved: {type(e).__name__}", file=sys.stderr)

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
        # Newest chats first: see CONV_DIRECTION.
        data = await call(client, creds, "GET", "/api/v2/sellerchat/get_conversation_list",
                          {"direction": CONV_DIRECTION, "type": "all", "page_size": PAGE_SIZE})
        convs = [c for c in (data.get("conversations") or []) if isinstance(c, dict) and c.get("conversation_id")
                 and c.get("to_id")]
        if st["baseline"] is None:
            st["baseline"] = time.time()
            for c in convs:
                st["marks"][str(c["conversation_id"])] = str(c.get("latest_message_id") or "")
            self._save_state()
            return 0
        handed, read = 0, 0
        for c in convs:
            if self._stop or read >= MAX_CHATS_PER_POLL:
                break
            cid = str(c["conversation_id"])
            latest = str(c.get("latest_message_id") or "")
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
        cid = str(conv["conversation_id"])
        chat = str(conv["to_id"])
        known = cid in st["marks"]
        data = await call(client, creds, "GET", "/api/v2/sellerchat/get_message",
                          {"conversation_id": cid, "page_size": PAGE_SIZE})
        msgs = [m for m in (data.get("messages") or []) if isinstance(m, dict) and m.get("message_id")]
        msgs.sort(key=lambda m: (_seconds(m.get("created_timestamp")), len(str(m["message_id"])),
                                 str(m["message_id"])))
        # The chat's latest message at the last look is history, and so is everything before it: cut there by id, so
        # a message written just before the first look is not answered whatever Shopee's clock says.
        mark = st["marks"].get(cid) or ""
        at = next((i for i, m in enumerate(msgs) if str(m["message_id"]) == mark), -1) if mark else -1
        for m in msgs[:at + 1]:
            self._mark_seen(str(m["message_id"]))
        msgs = msgs[at + 1:]
        floor = time.time() - FIRST_SIGHT_S if not known else 0.0
        handed = 0
        for m in msgs:
            mid = str(m["message_id"])
            if mid in st["seen_set"]:
                continue
            self._mark_seen(mid)
            if _seconds(m.get("created_timestamp")) < max(floor, (st["baseline"] or 0) - 120):
                continue                    # history: before this account was polled
            from_shop = str(m.get("from_shop_id") or "0") == self.shop_id
            if not from_shop:
                text = await self._message_text(client, m, chat)
                if text:
                    handed += 1
                    await self._on_customer(client, chat, text, m, conv)
            elif not _automatic(m) and not _was_sent_by_javis(chat, mid, str(_content(m).get("text") or "")):
                await self._on_staff(chat, m, conv)
        return handed

    async def _message_text(self, client, m: dict, chat: str) -> str:
        kind = str(m.get("message_type") or "").lower()
        c = _content(m)
        if kind == "text":
            return str(c.get("text") or "").strip()
        if kind == "image":
            url = str(c.get("url") or c.get("image_url") or c.get("thumb_url") or "")
            if not url.startswith("http"):
                return localefmt.chu("[Khách gửi một ảnh]", "[The customer sent an image]")
            try:
                path = await self._download(client, url, chat)
            except Exception as e:  # noqa: BLE001
                return f"[image: {type(e).__name__}]"
            return localefmt.chu(f"[Người dùng gửi ảnh qua Shopee, đã tải về: {path}]",
                                 f"[The user sent an image on Shopee, downloaded to: {path}]")
        if kind in ("item", "product"):
            return localefmt.chu(f"[Khách đang xem sản phẩm, mã {c.get('item_id', '')}]",
                                 f"[The customer is looking at product {c.get('item_id', '')}]")
        if kind == "order":
            return localefmt.chu(f"[Khách hỏi về đơn hàng {c.get('order_sn', '')}]",
                                 f"[The customer is asking about order {c.get('order_sn', '')}]")
        if kind == "sticker":
            return localefmt.chu("[Khách gửi một nhãn dán]", "[The customer sent a sticker]")
        if kind == "video":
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
        dest = d / f"shopee_{int(time.time() * 1000)}{ext}"
        dest.write_bytes(r.content)
        return dest

    async def _on_customer(self, client, chat: str, text: str, m: dict, conv: dict):
        if self._stop or (self.chat_ids and chat not in self.chat_ids):
            return
        self.last_inbound = time.time()
        name = str(conv.get("to_name") or "").strip()
        meta = {
            "platform": CHANNEL, "chat_id": chat, "chat_type": "private", "chat_title": name,
            "user_name": name, "username": name, "user_id": chat,
            "message_id": str(m.get("message_id") or ""), "bot_username": self.bot_username,
            "mentioned": False, "reply_to_bot": False, "network": NETWORK,
        }
        await self._dispatch(client, chat, text, meta)

    async def _on_staff(self, chat: str, m: dict, conv: dict):
        if not self.event_fn or str(m.get("message_type") or "").lower() != "text":
            return
        try:
            await self.event_fn("staff_sent", {
                "chat_id": chat, "account_id": self.account_id, "customer_name": str(conv.get("to_name") or ""),
                "platform": CHANNEL, "text": str(_content(m).get("text") or "").strip(),
                "message_id": str(m.get("message_id") or ""), "files": [],
                "ts": _seconds(m.get("created_timestamp")) or time.time()})
        except Exception as e:  # noqa: BLE001
            print(f"[shopee staff] {type(e).__name__}: {e}", file=sys.stderr)

    # ---- Sending --------------------------------------------------------------------------------------------------
    def _to_id(self, chat):
        s = str(chat or "").strip()
        if not _ID.match(s):
            raise ShopeeError(localefmt.chu("mã người mua không hợp lệ", "the buyer id is not valid"))
        return int(s)

    async def _send_text_with(self, client, chat, text):
        body = md_to_plain(text).strip()
        if not body:
            return True, ""
        try:
            to_id = self._to_id(chat)
            creds = self._creds_now()
            for part in chunks(body):
                data = await call(client, creds, "POST", "/api/v2/sellerchat/send_message",
                                  body={"to_id": to_id, "message_type": "text", "content": {"text": part}})
                _remember_sent(str(chat), str(data.get("message_id") or ""), part)
        except ShopeeError as e:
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
        """Images only: Shopee chat takes images, stickers and cards, not documents. `(ok, error)`."""
        p = Path(str(path or ""))
        if not chat:
            return False, localefmt.chu("thiếu cuộc chat để gửi", "no chat to send to")
        if not p.is_file():
            return False, localefmt.chu(f"không thấy file {p.name}", f"file {p.name} not found")
        if p.suffix.lower() not in (".jpg", ".jpeg", ".png", ".gif", ".webp"):
            return False, localefmt.chu("Shopee chỉ nhận ảnh trong chat", "Shopee chat only takes images")
        if p.stat().st_size > MAX_IMAGE_MB * 1024 * 1024:
            return False, localefmt.chu(f"{p.name} quá {MAX_IMAGE_MB} MB", f"{p.name} is over {MAX_IMAGE_MB} MB")
        try:
            to_id = self._to_id(chat)
            async with httpx.AsyncClient(timeout=httpx.Timeout(90.0)) as c:
                if str(caption or "").strip():
                    ok, err = await self._send_text_with(c, chat, caption)
                    if not ok:
                        return False, err
                creds = self._creds_now()
                up = await call(c, creds, "POST", "/api/v2/sellerchat/upload_image",
                                files={"file": (p.name, p.read_bytes())})
                url = str(up.get("url") or "")
                if not url:
                    return False, localefmt.chu("Shopee không trả địa chỉ ảnh", "Shopee returned no image URL")
                data = await call(c, creds, "POST", "/api/v2/sellerchat/send_message",
                                  body={"to_id": to_id, "message_type": "image", "content": {"image_url": url}})
                _remember_sent(str(chat), str(data.get("message_id") or ""))
        except ShopeeError as e:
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
            print(f"[shopee turn failed] {type(e).__name__}: {e}", file=sys.stderr)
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
                except ShopeeError as e:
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
                    print(f"[shopee {self.shop_id}] {self.last_error}", file=sys.stderr)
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


Transport = ShopeeBot


async def gui(tk: dict, chat_id: str, text: str, chat_type: str = "private"):
    token = str(tk.get("token") or "").strip()
    if not token:
        return False, localefmt.chu("tài khoản Shopee này chưa có thông tin đăng nhập",
                                    "this Shopee account has no credentials yet")
    return await ShopeeBot(token, "", None, giau_trang_thai=True, account_id=str(tk.get("id") or "")).send_text(
        chat_id, text)


async def send_file(tk: dict, chat_id: str, path: str, caption: str = "", chat_type: str = "private"):
    token = str(tk.get("token") or "").strip()
    if not token:
        return False, localefmt.chu("tài khoản Shopee này chưa có thông tin đăng nhập",
                                    "this Shopee account has no credentials yet")
    return await ShopeeBot(token, "", None, giau_trang_thai=True, account_id=str(tk.get("id") or "")).send_file(
        path, caption, chat=chat_id)
