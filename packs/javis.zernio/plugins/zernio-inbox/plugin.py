"""The "Load accounts" route of the Zernio inbox channel's account form (`TOKEN_FORM` in channels/zernio.py).

POST /ext/zernio-inbox/accounts (owner only: the route is not public), form body `api_key`. It lists the accounts of
that Zernio workspace that have direct messages, each with its network, so the form can warn before an account on a
network a core channel already answers. The key is used for this one call and not kept by the plugin. The Zernio API
code lives in the channel module; this route only calls it.
"""
from __future__ import annotations


async def _accounts(request, ctx):
    from starlette.responses import JSONResponse
    import channels
    import localefmt
    m = channels.module("zernio")
    if m is None:
        return JSONResponse({"ok": False, "error": localefmt.chu(
            "Kênh Zernio chưa chạy. Bật gói Zernio rồi thử lại.",
            "The Zernio channel is not running. Turn on the Zernio pack and try again.")}, status_code=409)
    form = await request.form()
    key = str(form.get("api_key") or "").strip()
    if not key:
        return JSONResponse({"ok": False, "error": localefmt.chu("Dán API key trước.", "Paste the API key first.")},
                            status_code=400)
    try:
        accounts = await m.list_accounts(key)
    except m.ZernioError as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    return {"ok": True, "accounts": [{k: a[k] for k in ("id", "name", "network")} for a in accounts]}


def register(ctx):
    ctx.register_http("accounts", _accounts, methods=("POST",))
