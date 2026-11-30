"""The account picker of the WhatsApp personal inbox channel's form (`TOKEN_FORM` in channels/whatsapp_personal.py).

GET /ext/whatsapp-inbox/connections (owner only: the route is not public) answers the WhatsApp personal connections
scanned on the Connections page: id, the label the owner gave and the number. Never their environment, session
folder or anything else. The connection code lives in the channel module; this route only calls it.
"""
from __future__ import annotations


def _channel():
    import channels
    return channels.module("whatsapp_personal")


async def _connections(request, ctx):
    from starlette.responses import JSONResponse
    import localefmt
    m = _channel()
    if m is None:
        return JSONResponse({"ok": False, "error": localefmt.chu(
            "Kênh WhatsApp cá nhân chưa chạy. Bật gói WhatsApp cá nhân rồi thử lại.",
            "The WhatsApp personal channel is not running. Turn on the WhatsApp personal pack and try again.")},
            status_code=409)
    return {"ok": True, "connections": m.public_connections()}


def register(ctx):
    ctx.register_http("connections", _connections, methods=("GET",))
