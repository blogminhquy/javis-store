"""The "Check page" route of the Pancake inbox channel's account form (`TOKEN_FORM` in channels/pancake.py).

POST /ext/pancake-inbox/check (owner only: the route is not public), form body `page_id` + `page_access_token`.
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


def register(ctx):
    ctx.register_http("check", _check, methods=("POST",))
