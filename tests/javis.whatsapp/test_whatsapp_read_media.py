"""`whatsapp_read_media` of javis.whatsapp (plugins/whatsapp-inbox/read_media.py), on a real Javis OS.

    JAVIS_OS_DIR=../javis-os python tests/javis.whatsapp/test_whatsapp_read_media.py

No WhatsApp, no ChatGPT: the channel's `call` answers like the CLI's `whatsapp_download_media`, and the describer is a
stand-in. Checks: the plugin registers the tool at the level that may write files, a file lands in the brain under its
own name and never outside it, two files of one name do not overwrite each other, an album comes back whole with one
description, failures are named, and several numbers ask which one."""
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

STORE = Path(__file__).resolve().parents[2]
PACK = STORE / "packs" / "javis.whatsapp"
ROOT = Path(os.environ.get("JAVIS_OS_DIR") or (STORE.parent / "javis-os")).resolve()
if not (ROOT / "server" / "image_vision.py").is_file():
    raise SystemExit(f"Javis OS checkout not found at {ROOT} (set JAVIS_OS_DIR)")
STATE = tempfile.mkdtemp(prefix="javis-whatsapp-media-")
os.environ["JAVIS_STATE_DIR"] = STATE
sys.path.insert(0, str(ROOT / "server"))
sys.dont_write_bytecode = True

import importlib.util  # noqa: E402

import channels  # noqa: E402
import image_vision  # noqa: E402

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (("  [" + str(extra)[:500] + "]") if extra and not cond else ""))
    if not cond:
        fails.append(name)


spec = importlib.util.spec_from_file_location("wa_inbox_plugin", PACK / "plugins" / "whatsapp-inbox" / "plugin.py")
plugin = importlib.util.module_from_spec(spec)
sys.modules["wa_inbox_plugin"] = plugin
spec.loader.exec_module(plugin)
TOOLS, ROUTES = {}, []
plugin.register(SimpleNamespace(register_http=lambda name, *a, **k: ROUTES.append(name),
                                register_tool=lambda **k: TOOLS.__setitem__(k["name"], k)))
tool = TOOLS.get("whatsapp_read_media") or {}
check("the plugin gives the tool and keeps the account picker", bool(tool) and ROUTES == ["connections"], [TOOLS, ROUTES])
check("it needs the level that may write files", tool.get("min_mode") == "safe", tool.get("min_mode"))
check("both languages describe it", tool.get("description") and tool.get("description_en"))

VAULT = Path(STATE) / "brain"
(VAULT / "attachments").mkdir(parents=True)
MEDIA = Path(STATE) / "connector-home" / "media"
MEDIA.mkdir(parents=True)
CONNS = [{"id": "c1", "label": "Shop", "account": "84900000001"}]
CALLS, ANSWER = [], {}


class WhatsAppError(Exception):
    pass


async def fake_call(conn_id, name, args):
    CALLS.append((conn_id, name, args))
    if isinstance(ANSWER["v"], Exception):
        raise ANSWER["v"]
    return ANSWER["v"]

real_module = channels.module
channels.module = lambda cid: (SimpleNamespace(public_connections=lambda: CONNS, call=fake_call, WhatsAppError=WhatsAppError)
                               if cid == "whatsapp_personal" else real_module(cid))
SEEN = []


async def describe(paths, question="", vault_root=None, labels=None, **_):
    SEEN.append((paths, question, labels))
    return {"ok": True, "text": "mặt bằng 5x20", "count": len(paths)}

image_vision.describe_images = describe
image_vision.connected = lambda: True


def item(mid, data, suffix, name=None, kind="file", text=""):
    p = MEDIA / (mid + suffix)
    p.write_bytes(data)
    return {"id": mid, "from": "Lan", "time": "2026-12-27 09:00", "type": kind, "text": text, "path": str(p),
            "bytes": len(data), "file": {"name": name, "mimetype": "x"}}


def run(**args):
    raw = asyncio.run(tool["handler"]({"chat_id": "12036@g.us", "message_id": "M", **args}, SimpleNamespace(vault_root=str(VAULT))))
    return raw if raw.startswith("ERROR") else json.loads(raw)


ANSWER["v"] = {"chat_id": "12036@g.us", "files": [item("D1", b"xlsx", ".xlsx", "Báo giá [T12].xlsx", text="[file: ...] xem giúp")]}
r = run(message_id="D1")
f = r["files"][0]
check("the CLI is asked for that very message", CALLS[-1] == ("c1", "whatsapp_download_media", {"chat_id": "12036@g.us", "message_id": "D1"}), CALLS[-1])
check("a document lands in the brain with the sender's name for it",
      f["path"].startswith("attachments/whatsapp/12036/D1_") and f["path"].endswith(".xlsx") and (VAULT / f["path"]).read_bytes() == b"xlsx", f)
check("it comes with who sent it and what they wrote", f["from"] == "Lan" and "xem giúp" in f["text"], f)
check("a document is a link, not a picture, and no description is asked", f["embed"].startswith("[Báo giá (T12).xlsx](") and not SEEN, [f, SEEN])

ANSWER["v"] = {"chat_id": "12036@g.us", "files": [item("D2", b"other", ".xlsx", "Báo giá [T12].xlsx")]}
r = run(message_id="D2")
check("another file of the same name does not overwrite it", (VAULT / f["path"]).read_bytes() == b"xlsx" and r["files"][0]["path"] != f["path"], r)

ANSWER["v"] = {"chat_id": "../../etc@g.us", "files": [
    dict(item("E1", b"x", ".pdf", "../../../evil.sh"), id="../E1")]}
r = run(message_id="E1")
inside = (VAULT / r["files"][0]["path"]).resolve()
check("a hostile chat id or file name stays in the attachments folder", inside.is_relative_to((VAULT / "attachments" / "whatsapp").resolve()) and inside.is_file(), r)

pics = [item(f"P{i}", b"\xff\xd8\xff" + bytes([i]), ".jpg", kind="image", text="[image] tầng %d" % i) for i in range(image_vision.MAX_IMAGES + 1)]
ANSWER["v"] = {"chat_id": "12036@g.us", "files": pics, "failed": [{"id": "PX", "error": "gone"}], "not_downloaded": ["PY"]}
r = run(message_id="ALB", question="diện tích?")
check("an album comes back whole, each picture ready to show", len(r["files"]) == len(pics) and all(x["embed"].startswith("![") for x in r["files"]), r)
check("ChatGPT looks at all of them, a few at a time, with the question", [len(s[0]) for s in SEEN] == [image_vision.MAX_IMAGES, 1]
      and SEEN[0][1] == "diện tích?" and "mặt bằng 5x20" in r["description"], SEEN)
check("what failed and what is left are named", r["failed"][0]["id"] == "PX" and r["not_downloaded"] == ["PY"], r)
SEEN.clear()
run(message_id="ALB", describe=False)
check("describe=false only downloads", not SEEN)
image_vision.connected = lambda: False
r = run(message_id="ALB")
check("without a ChatGPT plan the pictures still come, with no error", r["ok"] and "description" not in r and "description_error" not in r, r.keys())

ANSWER["v"] = WhatsAppError("the sender deleted this message")
check("the CLI's reason is passed on", run() == "ERROR: the sender deleted this message")
check("ids are required", run(message_id="").startswith("ERROR"))
CONNS.append({"id": "c2", "label": "Phu", "account": "84900000002"})
r = run()
check("with several numbers it asks which one, by id", r.startswith("ERROR") and "c1" in r and "c2" in r, r)
ANSWER["v"] = {"chat_id": "12036@g.us", "files": [item("D1", b"xlsx", ".xlsx", "a.xlsx")]}
run(connection_id="c2")
check("and connection_id picks one", CALLS[-1][0] == "c2", CALLS[-1])

print(f"\n{len(fails)} failed" if fails else "\nall passed")
sys.exit(1 if fails else 0)
