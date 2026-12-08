"""The account picker of the WeChat personal inbox channel's form (`TOKEN_FORM` in channels/wechat_personal.py).

GET /ext/wechat-inbox/connections (owner only: the route is not public) answers the WeChat personal connections
scanned on the Connections page: id, the label the owner gave and the account number WeChat reports. Never their
environment, session folder or anything else. The connection code lives in the channel module; this route only calls
it.
"""
from __future__ import annotations


def _channel():
    import channels
    return channels.module("wechat_personal")


async def _connections(request, ctx):
    from starlette.responses import JSONResponse
    import localefmt
    m = _channel()
    if m is None:
        return JSONResponse({"ok": False, "error": localefmt.chu(
            "Kênh WeChat cá nhân chưa chạy. Bật gói WeChat cá nhân rồi thử lại.",
            "The WeChat personal channel is not running. Turn on the WeChat personal pack and try again.")},
            status_code=409)
    return {"ok": True, "connections": m.public_connections()}


def register(ctx):
    ctx.register_http("connections", _connections, methods=("GET",))
