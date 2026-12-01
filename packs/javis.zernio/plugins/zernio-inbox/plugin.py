"""The routes of the Zernio inbox channel's account form (`TOKEN_FORM` in channels/zernio.py). Both are owner only (the
routes are not public).

GET  /ext/zernio-inbox/connections  the Zernio connections already on the Connections page: id and the label the owner
                                    gave, never a key. The form offers them first, so the key is not pasted twice.
POST /ext/zernio-inbox/accounts     form body `connection_id` (a connection above) or `api_key` (a pasted key). It lists
                                    the accounts of that Zernio workspace that have direct messages, each with its
                                    network, so the form can warn before an account on a network a core channel already
                                    answers. The key is used for this one call and not kept by the plugin.

The Zernio and connection code lives in the channel module; these routes only call it.
"""
from __future__ import annotations


def _not_running():
    from starlette.responses import JSONResponse
    import localefmt
    return JSONResponse({"ok": False, "error": localefmt.chu(
        "Kênh Zernio chưa chạy. Bật gói Zernio rồi thử lại.",
        "The Zernio channel is not running. Turn on the Zernio pack and try again.")}, status_code=409)


def _channel():
    import channels
    return channels.module("zernio")


async def _connections(request, ctx):
    m = _channel()
    if m is None:
        return _not_running()
    return {"ok": True, "connections": m.public_connections()}


async def _accounts(request, ctx):
    from starlette.responses import JSONResponse
    import localefmt
    m = _channel()
    if m is None:
        return _not_running()
    form = await request.form()
    conn = str(form.get("connection_id") or "").strip()
    key = str(form.get("api_key") or "").strip()
    if not conn and not key:
        return JSONResponse({"ok": False, "error": localefmt.chu("Chọn một kết nối Zernio hoặc dán API key trước.",
                                                                 "Pick a Zernio connection or paste the API key first.")},
                            status_code=400)
    try:
        accounts = await m.list_accounts(m.connection_key(conn, fresh=True) if conn else key)
    except m.ZernioError as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    return {"ok": True, "accounts": [{k: a[k] for k in ("id", "name", "network")} for a in accounts]}


def register(ctx):
    ctx.register_http("connections", _connections, methods=("GET",))
    ctx.register_http("accounts", _accounts, methods=("POST",))
