"""The javis.wechat pack and its CLI (mcp-nguon/javis-wechat), on a real Javis OS.

    JAVIS_OS_DIR=../javis-os python tests/javis.wechat/test_javis_wechat.py

No WeChat connection anywhere. Checks:
1. The connector: the MCP and the QR sign-in run the SAME pinned file in mcp/, the tool groups match the tools the
   CLI really has (send is danger, mark read is write, the rest read), every Vietnamese warning has its English
   counterpart, and the risk line is short enough to stand outside the (i) button.
2. The CLI package: NO dependency and no install script, so the file in mcp/ is all the code that runs; the session
   cookies can only go to WeChat's own hosts.
3. On Javis OS with the QR gate (server/qr_login.py, 0.681.0): the pack, copied into a temporary state dir and
   consented like the installer does, loads its connector, starts read-only, and the dashboard gets the warnings.
4. With node installed: the CLI's own tests pass (sign-in, chat ids, reading, sending brakes, re-login, all against a
   stand-in for WeChat's hosts on 127.0.0.1), and the MCP answers initialize and tools/list.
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
PACK = STORE / "packs" / "javis.wechat"
CLI = STORE / "mcp-nguon" / "javis-wechat"
ROOT = Path(os.environ.get("JAVIS_OS_DIR") or (STORE.parent / "javis-os")).resolve()
SERVER = ROOT / "server"

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (("  [" + str(extra)[:400] + "]") if extra and not cond else ""))
    if not cond:
        fails.append(name)


con = json.loads((PACK / "connectors" / "wechat-personal.json").read_text(encoding="utf-8"))
nguon = next(m for m in json.loads((STORE / "mcp" / "nguon.json").read_text(encoding="utf-8"))["mcp"]
             if m["ten"] == "javis-wechat")
tgz_url = f"--package=https://git.javisos.com/javis-store/raw/mcp/javis-wechat-{nguon['phien_ban']}.tgz"

# ---- 1. connector ------------------------------------------------------------------------------------------------
login_args = con["auth"]["login"]["args"]
check("MCP runs the pinned file in mcp/", tgz_url in con["args"] and con["args"][-2:] == ["javis-wechat", "mcp"], con["args"])
check("QR sign-in runs the same file", tgz_url in login_args and login_args[-3:] == ["javis-wechat", "login", "--json"], login_args)
check("one session folder per account", con.get("isolate_home") is True and con["transport"] == "stdio")

src = "\n".join(p.read_text(encoding="utf-8") for p in sorted((CLI / "lib").glob("*.mjs")))
tools = set(re.findall(r'name: "(wechat_[a-z_]+)"', src))
meta = con["tool_meta"]
check("tool groups cover exactly the CLI's tools", set(meta["read"]) | set(meta["write"]) | set(meta["danger"]) == tools,
      sorted(tools))
check("sending text or files is danger", meta["danger"] == ["wechat_send_message", "wechat_send_file"], meta["danger"])
check("marking read is write", meta["write"] == ["wechat_mark_read"], meta["write"])
# Asking WeChat for a sign-in QR for the SAME account changes nothing and sends nothing, and it is how a read-only
# connection gets back on its feet after WeChat ended the session, so it sits with the read tools.
check("signing in again is allowed on a read-only connection", "wechat_relogin" in meta["read"], meta["read"])
vi, en = con["auth"]["warnings"], con["i18n"]["en"]["warnings"]
check("warnings: 8 to 12 of them", 8 <= len(vi) <= 12, len(vi))
check("one warning is about the inbox bot answering customers", any("trả lời khách" in w and "khoá" in w for w in vi[-2:]), vi[-2:])
check("every warning has an English counterpart", len(vi) == len(en) and all(x.strip() for x in vi + en))
# blogminhquy/javis-os#2234: WeChat turns an account away on the phone, in its own words, and the web side only sees
# "scanned". The screen must say what those words mean and where to go next, in both languages.
refused = "Dịch vụ này chưa sử dụng được"
check("the warnings explain WeChat's 'service not available' refusal",
      any(refused in w and "Official Account" in w for w in vi) and any(refused in w and "unavailable" in w for w in en))
check("risk lines are short (they stand outside the (i) button)",
      len(con["risk"]) <= 100 and len(con["i18n"]["en"]["risk"]) <= 100, [len(con["risk"]), len(con["i18n"]["en"]["risk"])])
text = json.dumps(con, ensure_ascii=False) + (PACK / "javis-pack.yaml").read_text(encoding="utf-8")
check("no em or en dash anywhere in the pack", chr(0x2014) not in text and chr(0x2013) not in text)

# ---- 2. CLI package ------------------------------------------------------------------------------------------------
pj = json.loads((CLI / "package.json").read_text(encoding="utf-8"))
check("no dependency of any kind", not any(pj.get(k) for k in ("dependencies", "optionalDependencies", "peerDependencies",
                                                                 "bundledDependencies", "devDependencies")), pj)
check("no install script", not pj.get("scripts"), pj.get("scripts"))
check("package version matches mcp/nguon.json", pj["version"] == nguon["phien_ban"] and not nguon.get("thu_vien_ngoai"))
check("the code imports only Node's own modules and its own files",
      not [m for m in re.findall(r'(?:from|import\()\s*"([^"]+)"', src + (CLI / "cli.mjs").read_text(encoding="utf-8"))
           if not (m.startswith("node:") or m.startswith("./"))])
web = (CLI / "lib" / "web.mjs").read_text(encoding="utf-8")
host_ok = re.compile(re.search(r"const HOST_OK = /(.+)/;", web).group(1))
check("requests go to WeChat's web hosts only",
      all(host_ok.match(h) for h in ("wx.qq.com", "wx2.qq.com", "login.wx.qq.com", "file.wx2.qq.com", "webpush.web2.wechat.com",
                                     "web.wechat.com"))
      and not any(host_ok.match(h) for h in ("evil.com", "wx.qq.com.evil.com", "xwx.qq.com", "qq.com", "wx.qq.com.cn",
                                             "login.weixin.qq.com.evil.io", "a.b.wx.qq.com")))
check("no child process, no eval", not re.search(r"child_process|\beval\(|new Function\(", src))
with tarfile.open(STORE / "mcp" / f"javis-wechat-{nguon['phien_ban']}.tgz") as tar:
    names = set(tar.getnames())
check("the packed file carries the CLI and nothing to install", {"package/cli.mjs", "package/lib/web.mjs"} <= names
      and "package/npm-shrinkwrap.json" not in names and not [n for n in names if "node_modules" in n], names)
check("tests are not shipped to users", not [n for n in names if "/test/" in n])

# ---- 3. on Javis OS ------------------------------------------------------------------------------------------------
if not (SERVER / "qr_login.py").is_file():
    print(f"skip Javis OS part: {ROOT} has no QR gate (server/qr_login.py, Javis OS 0.681.0)")
else:
    STATE = tempfile.mkdtemp(prefix="javis-wechat-pack-")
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
    dest = Path(STATE) / "packs" / "javis.wechat"
    shutil.copytree(PACK, dest)
    packs.LEDGER.write_text(json.dumps({"javis.wechat": {"enabled": True, "code_digest": _digest_thu_muc(dest)}}),
                            encoding="utf-8")
    packs.invalidate()
    rec = next((p for p in packs._quet()[0] if p["id"] == "javis.wechat"), {})
    check("Javis loads the pack without errors", rec.get("ok") and not rec.get("error"), rec.get("error"))
    c = mcp_catalog.get("wechat-personal")
    check("the connector is in the catalog, read-only", c is not None and c.get("default_perm") == "readonly")
    ui = {x["id"]: x for x in mcp_catalog.public_catalog()}.get("wechat-personal") or {}
    check("the dashboard gets a QR sign-in with the warnings", ui.get("qr_login") is True and ui.get("warnings") == vi, ui)
    real = localefmt.ngon_ngu_giao_dien
    localefmt.ngon_ngu_giao_dien = lambda: "en"
    try:
        ui_en = {x["id"]: x for x in mcp_catalog.public_catalog()}.get("wechat-personal") or {}
    finally:
        localefmt.ngon_ngu_giao_dien = real
    check("an English dashboard gets the English warnings", ui_en.get("warnings") == en and ui_en.get("name") == "WeChat personal")

# ---- 4. the CLI itself ---------------------------------------------------------------------------------------------
node = shutil.which("node")
if not node:
    print("skip CLI part: node not installed")
else:
    work = Path(tempfile.mkdtemp(prefix="javis-wechat-cli-")) / "cli"
    shutil.copytree(CLI, work)
    t = subprocess.run([node, "test/tools.test.mjs"], cwd=work, capture_output=True, text=True, timeout=180)
    check("the CLI's own tests pass", t.returncode == 0 and "all passed" in t.stdout, (t.stdout + t.stderr)[-800:])
    env = dict(os.environ, JAVIS_WECHAT_DIR=str(work.parent / "session"))
    msgs = "\n".join(json.dumps(m) for m in (
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "wechat_status", "arguments": {}}})) + "\n"
    p = subprocess.run([node, "cli.mjs", "mcp"], cwd=work, input=msgs, capture_output=True, text=True, timeout=60, env=env)
    out = {}
    for line in p.stdout.splitlines():
        try:
            m = json.loads(line)
            out[m.get("id")] = m
        except ValueError:
            check("stdout carries only JSON-RPC", False, line)
    listed = {t["name"] for t in (out.get(2, {}).get("result") or {}).get("tools", [])}
    check("MCP answers initialize", (out.get(1, {}).get("result") or {}).get("serverInfo", {}).get("name") == "javis-wechat")
    check("MCP lists exactly the connector's tools", listed == tools, listed)
    status = json.loads(((out.get(3, {}).get("result") or {}).get("content") or [{}])[0].get("text") or "{}")
    check("without a session it says so instead of opening a QR", status.get("state") == "not_signed_in", status)
    v = subprocess.run([node, "cli.mjs", "--version"], cwd=work, capture_output=True, text=True, timeout=30)
    check("the CLI reports the packed version", v.stdout.strip() == nguon["phien_ban"], v.stdout)
    shutil.rmtree(work.parent, ignore_errors=True)

print()
print(f"{len(fails)} failed" if fails else "all passed")
sys.exit(1 if fails else 0)
