"""Two things that go with the WhatsApp personal pack: the account picker of the inbox channel's form (`TOKEN_FORM` in
channels/whatsapp_personal.py), and the tool `whatsapp_read_media` (read_media.py).

GET /ext/whatsapp-inbox/connections (owner only: the route is not public) answers the WhatsApp personal connections
scanned on the Connections page: id, the label the owner gave and the number. Never their environment, session
folder or anything else. The connection code lives in the channel module; this route only calls it.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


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


def _load(part: str):
    """Load a file that sits next to this one (an older Javis did not treat a plugin folder as a package)."""
    name = f"{__name__}__{part}"
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parent / f"{part}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return module


def register(ctx):
    ctx.register_http("connections", _connections, methods=("GET",))
    _load("read_media").register(ctx)
