"""Shop authorization for the Shopee inbox channel (channels/shopee.py holds the API and the store).

    POST /ext/shopee-inbox/shops      owner only. The form's "Load shops": saves the app (key encrypted) and lists the
                                      shops that already authorized it.
    GET  /ext/shopee-inbox/authorize  owner only. Makes a one-use state and sends the owner to Shopee's authorization
                                      page, with this Javis's callback (state inside) as the redirect.
    GET  /ext/shopee-inbox/callback   public: Shopee sends the owner's browser back here with `code`, `shop_id` and the
                                      state. Nothing happens without a fresh state made by authorize.
"""
from __future__ import annotations

import html


def _channel():
    import channels
    return channels.module("shopee")


# The status page after an authorization. Same theme rule as the other pack pages (javis.gate): light by default, dark
# when the dashboard's saved choice says so (`localStorage["javis.theme"]`), never `prefers-color-scheme`.
_THEME_JS = (
    "(function(){try{var m=localStorage.getItem('javis.theme'),L=m!=='dark'&&m!=='dim';"
    "if(m==='auto'){var p=/^(\\d{1,2}):(\\d{2})-(\\d{1,2}):(\\d{2})$/.exec("
    "localStorage.getItem('javis.theme.schedule')||'')||[0,6,0,18,0],a=p[1]*60+ +p[2],b=p[3]*60+ +p[4],"
    "d=new Date(),n=d.getHours()*60+d.getMinutes();L=a!==b&&(a<b?n>=a&&n<b:n>=a||n<b);}"
    "if(!L){document.documentElement.setAttribute('data-theme','dark');}"
    "}catch(e){}})();")
_CSS = (":root{color-scheme:light;--nen:#fbf9f7;--chu:#1c1a24;--tot:#15803d;--loi:#c81e1e}"
        ":root[data-theme=dark]{color-scheme:dark;--nen:#0e0e16;--chu:#f3f3fb;--tot:#4ade80;--loi:#f87171}"
        "body{margin:0;padding:24px 16px;background:var(--nen);color:var(--chu);"
        "font:17px/1.5 'Be Vietnam Pro',system-ui,sans-serif}h1{font-size:22px;margin:0 0 12px}"
        ".ok{color:var(--tot)}.no{color:var(--loi)}")


def _page(title: str, body: str, ok: bool) -> str:
    return ("<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,"
            "initial-scale=1'><link rel='stylesheet' href='/static/fonts/fonts.css'><title>Shopee</title>"
            f"<script>{_THEME_JS}</script><style>{_CSS}</style></head><body>"
            f"<h1 class='{'ok' if ok else 'no'}'>{html.escape(title)}</h1><p>{html.escape(body)}</p></body></html>")


async def _shops(request, ctx):
    from starlette.responses import JSONResponse
    import localefmt
    m = _channel()
    if m is None:
        return JSONResponse({"ok": False, "error": localefmt.chu("Kênh Shopee chưa chạy. Bật gói rồi thử lại.",
                                                                  "The Shopee channel is not running.")}, 409)
    form = await request.form()
    partner_id = str(form.get("partner_id") or "").strip()
    try:
        m.save_app(partner_id, str(form.get("partner_key") or "").strip())
    except ValueError:
        return JSONResponse({"ok": False, "error": localefmt.chu("Partner ID không hợp lệ (phải là dãy số).",
                                                                  "The Partner ID is not valid (it must be a number).")},
                            400)
    shops = m.shops_of(partner_id)
    if not shops:
        return JSONResponse({"ok": False, "error": localefmt.chu(
            "Chưa có shop nào cấp quyền cho app này. Đặt Redirect URL Domain cho app, mở Link cấp quyền, đăng nhập "
            "bằng tài khoản shop và đồng ý, rồi bấm Tải shop lần nữa.",
            "No shop has authorized this app yet. Set the app's Redirect URL Domain, open the Authorization link, sign "
            "in with the shop's account and agree, then press Load shops again.")}, 400)
    for s in shops:
        s["name"] = s["name"] + (f" ({s['region']})" if s.get("region") else "")
    return {"ok": True, "shops": [{k: s[k] for k in ("id", "name", "network")} for s in shops]}


async def _authorize(request, ctx):
    from starlette.responses import RedirectResponse
    import localefmt
    import web_security
    m = _channel()
    partner_id = str(request.query_params.get("partner_id") or "").strip()
    a = m.app_of(partner_id) if m else {}
    if not m or not a.get("partner_key"):
        return _page(localefmt.chu("Chưa đủ thông tin app", "The app is not set up yet"), localefmt.chu(
            "Điền Partner ID và Partner key trên form thêm tài khoản, bấm Tải shop một lần để Javis lưu app, rồi mở "
            "lại link này.",
            "Fill in the Partner ID and Partner key on the add-account form, press Load shops once so Javis saves the "
            "app, then open this link again."), False)
    base = web_security.external_base(request.url.scheme, request.url.netloc,
                                      request.headers.get("x-forwarded-proto", ""),
                                      request.headers.get("x-forwarded-host", ""))
    redirect = f"{base}{m.CALLBACK_PATH}?state={m.new_state(partner_id)}"
    return RedirectResponse(m.authorize_url(partner_id, redirect), status_code=302)


async def _callback(request, ctx):
    import localefmt
    m = _channel()
    q = request.query_params
    partner_id = m.take_state(q.get("state")) if m else ""
    code = str(q.get("code") or "").strip()
    if not partner_id or not code:
        return _page(localefmt.chu("Link cấp quyền đã hết hạn", "The authorization link has expired"), localefmt.chu(
            "Mở lại Link cấp quyền trên form thêm tài khoản của Javis.",
            "Open the Authorization link on Javis's add-account form again."), False)
    try:
        shop = await m.complete_authorization(partner_id, code, str(q.get("shop_id") or "").strip())
    except m.ShopeeError as e:
        return _page(localefmt.chu("Chưa cấp quyền được", "The authorization did not go through"), str(e), False)
    return _page(localefmt.chu("Đã cấp quyền", "Authorized"), localefmt.chu(
        f"Shop: {shop['shop_name']}. Quay lại form thêm tài khoản của Javis, bấm Tải shop rồi chọn shop.",
        f"Shop: {shop['shop_name']}. Go back to Javis's add-account form, press Load shops and pick the shop."), True)


def register(ctx):
    ctx.register_http("shops", _shops, methods=("POST",))
    ctx.register_http("authorize", _authorize)
    ctx.register_http("callback", _callback, public=True, no_cookie=True)
