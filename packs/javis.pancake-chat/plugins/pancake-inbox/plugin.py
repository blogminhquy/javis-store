"""The routes of the Pancake inbox channel (channels/pancake.py).

POST /ext/pancake-inbox/check (owner only: the route is not public), form body `page_id` + `page_access_token`: the
"Check page" button of the account form (`TOKEN_FORM`).

POST (and GET, for Pancake's Verify button) /ext/pancake-inbox/webhook?k=<secret> (public, no cookie): Pancake's optional webhook. Pancake signs nothing, so
the secret in the address is the only check, and a call only wakes the page's poller, which reads from the API with
the page's own token (`on_webhook`). Answers 200 fast whatever the body holds: Pancake suspends a webhook that fails
often. Bodies over 256 KB are refused unread.
It asks Pancake whether the two work and answers ONE option for the form's select: the page, named by its network,
with that network in `network`, so the form can warn before a page on a network a core channel already answers.
The Pancake API code lives in the channel module; this route only calls it, so there is one copy of it.
"""
from __future__ import annotations


def _channel():
    import channels
    return channels.module("pancake")


async def _check(request, ctx):
    from starlette.responses import JSONResponse
    import localefmt
    m = _channel()
    if m is None:
        return JSONResponse({"ok": False, "error": localefmt.chu(
            "Kênh Pancake chưa chạy. Bật gói Pancake hội thoại rồi thử lại.",
            "The Pancake channel is not running. Turn on the Pancake pack and try again.")}, status_code=409)
    form = await request.form()
    cr = m.split_credentials({"page_id": form.get("page_id") or "", "page_access_token": form.get("page_access_token") or ""})
    r = await m.check_page(cr)
    if not r.get("ok"):
        return JSONResponse({"ok": False, "error": r.get("error") or "", "code": r.get("code") or ""}, status_code=400)
    return {"ok": True, "pages": [{"id": cr["page_id"], "name": r["name"], "network": r["network"]}]}


MAX_WEBHOOK_BODY = 256 * 1024


async def _webhook(request, ctx):
    from starlette.responses import JSONResponse
    import json
    m = _channel()
    if m is None or not hasattr(m, "on_webhook"):
        return JSONResponse({"ok": False}, status_code=404)
    secret = str(request.query_params.get("k") or "")
    if request.method == "GET":
        # Pancake's "Verify" button on its webhook settings may only open the address: answer 200 with the right
        # secret, never wake anything.
        status, answer = m.on_webhook(secret, None, verify_only=True)
        return JSONResponse(answer, status_code=status)
    try:
        size = int(request.headers.get("content-length") or 0)
    except ValueError:
        size = 0
    if size > MAX_WEBHOOK_BODY:
        return JSONResponse({"ok": False}, status_code=413)
    raw = await request.body()
    if len(raw) > MAX_WEBHOOK_BODY:
        return JSONResponse({"ok": False}, status_code=413)
    try:
        body = json.loads(raw or b"{}")
    except ValueError:
        body = {}
    status, answer = m.on_webhook(secret, body)
    return JSONResponse(answer, status_code=status)


def register(ctx):
    ctx.register_http("check", _check, methods=("POST",))
    ctx.register_http("webhook", _webhook, methods=("GET", "POST"), public=True, no_cookie=True)
