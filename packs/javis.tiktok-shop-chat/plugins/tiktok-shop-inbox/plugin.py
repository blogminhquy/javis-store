"""Shop authorization for the TikTok Shop inbox channel (channels/tiktok_shop.py holds the API and the store).

    POST /ext/tiktok-shop-inbox/shops      owner only. The form's "Load shops": saves the app (secret encrypted) and
                                           lists the shops that already authorized it.
    GET  /ext/tiktok-shop-inbox/authorize  owner only. Makes a one-use state and sends the owner to TikTok Shop's
                                           authorization page for the app.
    GET  /ext/tiktok-shop-inbox/callback   public: TikTok Shop sends the owner's browser back here with `code` and the
                                           state. Nothing happens without a fresh state made by authorize.
"""
from __future__ import annotations

import html


def _channel():
    import channels
    return channels.module("tiktok_shop")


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
            "initial-scale=1'><link rel='stylesheet' href='/static/fonts/fonts.css'><title>TikTok Shop</title>"
            f"<script>{_THEME_JS}</script><style>{_CSS}</style></head><body>"
            f"<h1 class='{'ok' if ok else 'no'}'>{html.escape(title)}</h1><p>{html.escape(body)}</p></body></html>")


async def _shops(request, ctx):
    from starlette.responses import JSONResponse
    import localefmt
    m = _channel()
    if m is None:
        return JSONResponse({"ok": False, "error": localefmt.chu("Kênh TikTok Shop chưa chạy. Bật gói rồi thử lại.",
                                                                  "The TikTok Shop channel is not running.")}, 409)
    form = await request.form()
    app_key = str(form.get("app_key") or "").strip()
    try:
        m.save_app(app_key, str(form.get("app_secret") or "").strip(), str(form.get("service_id") or "").strip())
    except ValueError:
        return JSONResponse({"ok": False, "error": localefmt.chu("App key không hợp lệ.", "The App key is not valid.")},
                            400)
    shops = m.shops_of(app_key)
    if not shops:
        return JSONResponse({"ok": False, "error": localefmt.chu(
            "Chưa có shop nào cấp quyền cho app này. Dán địa chỉ chuyển hướng vào app, mở Link cấp quyền, đồng ý bằng "
            "tài khoản chủ shop, rồi bấm Tải shop lần nữa.",
            "No shop has authorized this app yet. Put the redirect address in the app, open the Authorization link, "
            "agree as the shop owner, then press Load shops again.")}, 400)
    for s in shops:
        s["name"] = s["name"] + (f" ({s['region']})" if s.get("region") else "")
    return {"ok": True, "shops": [{k: s[k] for k in ("id", "name", "network")} for s in shops]}


async def _authorize(request, ctx):
    from starlette.responses import RedirectResponse
    import localefmt
    m = _channel()
    app_key = str(request.query_params.get("app_key") or "").strip()
    a = m.app_of(app_key) if m else {}
    if not m or not a.get("app_secret") or not a.get("service_id"):
        return _page(localefmt.chu("Chưa đủ thông tin app", "The app is not set up yet"), localefmt.chu(
            "Điền App key, App secret và Service ID trên form thêm tài khoản, bấm Tải shop một lần để Javis lưu app, "
            "rồi mở lại link này.",
            "Fill in the App key, App secret and Service ID on the add-account form, press Load shops once so Javis "
            "saves the app, then open this link again."), False)
    return RedirectResponse(m.authorize_url(app_key, m.new_state(app_key)), status_code=302)


async def _callback(request, ctx):
    import localefmt
    m = _channel()
    q = request.query_params
    app_key = m.take_state(q.get("state")) if m else ""
    code = str(q.get("code") or "").strip()
    if not app_key or not code:
        return _page(localefmt.chu("Link cấp quyền đã hết hạn", "The authorization link has expired"), localefmt.chu(
            "Mở lại Link cấp quyền trên form thêm tài khoản của Javis.",
            "Open the Authorization link on Javis's add-account form again."), False)
    try:
        shops = await m.complete_authorization(app_key, code)
    except m.TikTokShopError as e:
        return _page(localefmt.chu("Chưa cấp quyền được", "The authorization did not go through"), str(e), False)
    names = ", ".join(s["shop_name"] for s in shops) or "-"
    return _page(localefmt.chu("Đã cấp quyền", "Authorized"), localefmt.chu(
        f"Shop: {names}. Quay lại form thêm tài khoản của Javis, bấm Tải shop rồi chọn shop.",
        f"Shops: {names}. Go back to Javis's add-account form, press Load shops and pick the shop."), True)


def register(ctx):
    ctx.register_http("shops", _shops, methods=("POST",))
    ctx.register_http("authorize", _authorize)
    ctx.register_http("callback", _callback, public=True, no_cookie=True)
