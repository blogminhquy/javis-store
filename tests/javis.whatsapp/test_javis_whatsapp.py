"""The javis.whatsapp pack and its CLI (mcp-nguon/javis-whatsapp), on a real Javis OS.

    JAVIS_OS_DIR=../javis-os python tests/javis.whatsapp/test_javis_whatsapp.py

No WhatsApp connection anywhere. Checks:
1. The connector: the MCP and the QR sign-in run the SAME pinned file in mcp/, the tool groups match the tools the
   CLI really has (send is danger, mark read is write, the rest read), every Vietnamese warning has its English
   counterpart, and the risk line is short enough to stand outside the (i) button.
2. The CLI package: one dependency at an exact version, npm-shrinkwrap.json inside the package and current.
3. On Javis OS with the QR gate (server/qr_login.py, 0.681.0): the pack, copied into a temporary state dir and
   consented like the installer does, loads its connector, starts read-only, and the dashboard gets the warnings.
4. When npm can reach the registry: the locked tree installs with `npm ci`, the CLI's own tests pass (store, message
   text, sending brakes, on fake messages and a fake socket), and the MCP answers initialize and tools/list.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

STORE = Path(__file__).resolve().parents[2]
PACK = STORE / "packs" / "javis.whatsapp"
CLI = STORE / "mcp-nguon" / "javis-whatsapp"
ROOT = Path(os.environ.get("JAVIS_OS_DIR") or (STORE.parent / "javis-os")).resolve()
SERVER = ROOT / "server"

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (("  [" + str(extra)[:400] + "]") if extra and not cond else ""))
    if not cond:
        fails.append(name)


con = json.loads((PACK / "connectors" / "whatsapp-personal.json").read_text(encoding="utf-8"))
check("the connector sets no hub call cap (no sending ceiling)", "rate_limit" not in con, con.get("rate_limit"))
nguon = next(m for m in json.loads((STORE / "mcp" / "nguon.json").read_text(encoding="utf-8"))["mcp"]
             if m["ten"] == "javis-whatsapp")
tgz_url = f"--package=https://git.javisos.com/javis-store/raw/mcp/javis-whatsapp-{nguon['phien_ban']}.tgz"

# ---- 1. connector ------------------------------------------------------------------------------------------------
login_args = con["auth"]["login"]["args"]
check("MCP runs the pinned file in mcp/", tgz_url in con["args"] and con["args"][-2:] == ["javis-whatsapp", "mcp"], con["args"])
check("QR sign-in runs the same file", tgz_url in login_args and login_args[-3:] == ["javis-whatsapp", "login", "--json"], login_args)
check("one session folder per account", con.get("isolate_home") is True and con["transport"] == "stdio")

src = "\n".join(p.read_text(encoding="utf-8") for p in sorted((CLI / "lib").glob("*.mjs")))
tools = set(re.findall(r'name: "(whatsapp_[a-z_]+)"', src))
meta = con["tool_meta"]
check("tool groups cover exactly the CLI's tools", set(meta["read"]) | set(meta["write"]) | set(meta["danger"]) == tools,
      sorted(tools))
check("sending text or files is danger", meta["danger"] == ["whatsapp_send_message", "whatsapp_send_file"], meta["danger"])
check("marking read is write", meta["write"] == ["whatsapp_mark_read"], meta["write"])
vi, en = con["auth"]["warnings"], con["i18n"]["en"]["warnings"]
check("warnings: 8 to 12 of them", 8 <= len(vi) <= 12, len(vi))
check("one warning is about the inbox bot answering customers", any("trả lời khách" in w and "khoá" in w for w in vi[-2:]), vi[-2:])
check("every warning has an English counterpart", len(vi) == len(en) and all(x.strip() for x in vi + en))
check("risk lines are short (they stand outside the (i) button)",
      len(con["risk"]) <= 100 and len(con["i18n"]["en"]["risk"]) <= 100, [len(con["risk"]), len(con["i18n"]["en"]["risk"])])
text = json.dumps(con, ensure_ascii=False) + (PACK / "javis-pack.yaml").read_text(encoding="utf-8")
check("no em or en dash anywhere in the pack", chr(0x2014) not in text and chr(0x2013) not in text)

# No sending cap (since CLI 1.0.1, pack 1.1.1): the warnings and the guide name no ceiling, and say instead that
# sending a lot or to strangers raises the ban risk, and to start slow.
guide = (STORE / "huong-dan" / "whatsapp-ca-nhan.md").read_text(encoding="utf-8")
cap_vi = re.compile(r"\d+\s+(tin|người mới|câu trả lời)[^.;]{0,20}mỗi\s+(phút|ngày)", re.I)
cap_en = re.compile(r"\d+\s+(messages|replies|answers|new people)?\s*(a|per)\s+(minute|day)", re.I)
check("no numeric sending cap in the Vietnamese warnings", not [w for w in vi if cap_vi.search(w)],
      [cap_vi.search(w).group(0) for w in vi if cap_vi.search(w)])
check("no numeric sending cap in the English warnings", not [w for w in en if cap_en.search(w)],
      [cap_en.search(w).group(0) for w in en if cap_en.search(w)])
check("no numeric sending cap in the guide", not cap_vi.search(guide), cap_vi.search(guide) and cap_vi.search(guide).group(0))
check("a warning says there is no cap, that sending a lot or to strangers raises the risk, and to start slow",
      any("không giới hạn" in w and "người lạ" in w and "Bắt đầu chậm" in w for w in vi)
      and any("no cap" in w and "strangers" in w and "Start slow" in w for w in en), vi[:3])
check("the guide says the same", "không giới hạn" in guide and "người lạ" in guide and "Bắt đầu chậm" in guide)
lim = (CLI / "lib" / "limits.mjs").read_text(encoding="utf-8")
envs = re.findall(r'"(JAVIS_WHATSAPP_MAX_[A-Z_]+)"', lim)
check("the CLI reads its four caps from the environment only, with no default number",
      len(envs) == 4 and not re.search(r'"JAVIS_WHATSAPP_MAX_[A-Z_]+"\s*,\s*\d', lim), envs)
check("the old CLI file stays in mcp/ for packs not updated yet",
      all((STORE / "mcp" / f"javis-whatsapp-{c['phien_ban']}.tgz").is_file() for c in nguon.get("ban_cu") or []))

# ---- 2. CLI package ------------------------------------------------------------------------------------------------
pj = json.loads((CLI / "package.json").read_text(encoding="utf-8"))
check("one dependency, exact version, matching mcp/nguon.json",
      pj["dependencies"] == nguon["thu_vien_ngoai"] and re.match(r"^\d+\.\d+\.\d+(-[0-9A-Za-z.]+)?$",
                                                                  next(iter(pj["dependencies"].values()))), pj["dependencies"])
check("package version matches mcp/nguon.json", pj["version"] == nguon["phien_ban"])
sw = json.loads((CLI / "npm-shrinkwrap.json").read_text(encoding="utf-8"))
check("shrinkwrap is current", sw["packages"][""]["dependencies"] == pj["dependencies"])
with tarfile.open(STORE / "mcp" / f"javis-whatsapp-{nguon['phien_ban']}.tgz") as tar:
    names = set(tar.getnames())
check("the packed file carries the shrinkwrap and the CLI", {"package/npm-shrinkwrap.json", "package/cli.mjs"} <= names, names)
check("tests are not shipped to users", not [n for n in names if "/test/" in n])

# ---- 3. on Javis OS ------------------------------------------------------------------------------------------------
if not (SERVER / "qr_login.py").is_file():
    print(f"skip Javis OS part: {ROOT} has no QR gate (server/qr_login.py, Javis OS 0.681.0)")
else:
    STATE = tempfile.mkdtemp(prefix="javis-whatsapp-pack-")
    os.environ["JAVIS_STATE_DIR"] = STATE
    sys.path.insert(0, str(SERVER))
    import localefmt  # noqa: E402
    import mcp_catalog  # noqa: E402
    import packs  # noqa: E402
    from plugins_host import _digest_thu_muc  # noqa: E402

    # A checkout that has the gate but no release number for it yet (a branch, or main before the release bot ran)
    # reads as the version the gate ships in, so the pack's compat check passes there too.
    want = re.search(r'app: ">=([0-9.]+)"', (PACK / "javis-pack.yaml").read_text(encoding="utf-8")).group(1)
    if packs._ver(packs._app_version()) < packs._ver(want):
        packs._app_version = lambda: want
    dest = Path(STATE) / "packs" / "javis.whatsapp"
    shutil.copytree(PACK, dest)
    packs.LEDGER.write_text(json.dumps({"javis.whatsapp": {"enabled": True, "code_digest": _digest_thu_muc(dest)}}),
                            encoding="utf-8")
    packs.invalidate()
    rec = next((p for p in packs._quet()[0] if p["id"] == "javis.whatsapp"), {})
    check("Javis loads the pack without errors", rec.get("ok") and not rec.get("error"), rec.get("error"))
    c = mcp_catalog.get("whatsapp-personal")
    check("the connector is in the catalog, read-only", c is not None and c.get("default_perm") == "readonly")
    ui = {x["id"]: x for x in mcp_catalog.public_catalog()}.get("whatsapp-personal") or {}
    check("the dashboard gets a QR sign-in with the warnings", ui.get("qr_login") is True and ui.get("warnings") == vi, ui)
    real = localefmt.ngon_ngu_giao_dien
    localefmt.ngon_ngu_giao_dien = lambda: "en"
    try:
        ui_en = {x["id"]: x for x in mcp_catalog.public_catalog()}.get("whatsapp-personal") or {}
    finally:
        localefmt.ngon_ngu_giao_dien = real
    check("an English dashboard gets the English warnings", ui_en.get("warnings") == en and ui_en.get("name") == "WhatsApp personal")

# ---- 4. the CLI itself ---------------------------------------------------------------------------------------------
npm, node = shutil.which("npm"), shutil.which("node")
if not (npm and node):
    print("skip CLI part: node/npm not installed")
else:
    work = Path(tempfile.mkdtemp(prefix="javis-whatsapp-cli-")) / "cli"
    shutil.copytree(CLI, work)
    r = subprocess.run([npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=work, capture_output=True, text=True)
    if r.returncode != 0 and ("ENOTFOUND" in r.stderr or "EAI_AGAIN" in r.stderr or "ECONNREFUSED" in r.stderr):
        print("skip CLI part: the npm registry is not reachable")
    else:
        check("the locked tree installs with npm ci", r.returncode == 0, r.stderr[-600:])
        if r.returncode == 0:
            t = subprocess.run([node, "test/tools.test.mjs"], cwd=work, capture_output=True, text=True, timeout=120)
            check("the CLI's own tests pass", t.returncode == 0 and "all passed" in t.stdout, (t.stdout + t.stderr)[-800:])
            env = dict(os.environ, JAVIS_WHATSAPP_DIR=str(work.parent / "session"))
            msgs = "\n".join(json.dumps(m) for m in (
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "whatsapp_status", "arguments": {}}})) + "\n"
            p = subprocess.run([node, "cli.mjs", "mcp"], cwd=work, input=msgs, capture_output=True, text=True, timeout=60, env=env)
            out = {}
            for line in p.stdout.splitlines():
                try:
                    m = json.loads(line)
                    out[m.get("id")] = m
                except ValueError:
                    check("stdout carries only JSON-RPC", False, line)
            listed = {t["name"] for t in (out.get(2, {}).get("result") or {}).get("tools", [])}
            check("MCP answers initialize", (out.get(1, {}).get("result") or {}).get("serverInfo", {}).get("name") == "javis-whatsapp")
            check("MCP lists exactly the connector's tools", listed == tools, listed)
            status = json.loads(((out.get(3, {}).get("result") or {}).get("content") or [{}])[0].get("text") or "{}")
            check("without a session it says so instead of opening a QR", status.get("state") == "not_signed_in", status)
    shutil.rmtree(work.parent, ignore_errors=True)

print()
print(f"{len(fails)} failed" if fails else "all passed")
sys.exit(1 if fails else 0)
