"""javis.gate 2.0.0: ChatGPT and Claude connect through OAuth and post into a Javis chat.

    JAVIS_OS_DIR=/path/to/javis-os python tests/javis.gate/test_gate.py      (no network)

Runs the real Javis OS app with the pack installed through the real installer, then walks the whole path an outside
AI takes: dynamic client registration with Claude's callback, the owner's consent page, the token exchange, then MCP
calls on /ext/javis-gate/mcp. The model behind Javis is a fake OpenRouter (HTTP mocked), so the chat turn is real.

Locks:
1. Redirects: ChatGPT, Claude and localhost (Claude Code / Desktop) yes; any other host no.
2. The four chat tools are listed on the Gate; javis_chat_send only at Full access.
3. javis_chat_send posts into the chat, Javis answers, and the stored message carries the sender "Claude".
4. Upgrade from javis.javis-trong-chatgpt 1.x: the token issued before the update still works, on the OLD address.
5. Notes (Javis 0.441.0+): javis_chat_note saves the owner's decision into a "Từ Claude: <title>" chat.
6. Model and effort (gate 2.2.0, on a Javis OS that has javis_chat_models): through this pack's own OAuth door, the
   outside AI pins a chat's model and effort (the effort stays on the chat from Javis OS 0.704.1), the consent page
   says so, and javis_chat_updates hands over a result it did not wait for.
7. Other AI tools (gate 2.2.0, any Javis OS): an unknown redirect address is refused but listed for the owner, who
   alone can allow it (https or an app scheme, never http); a personal key, made by the owner only, connects a tool
   that only sends a header, labels its messages with the key's name, and dies on revoke or "disconnect all".
8. The pack's page (gate 2.2.1, owner 15/11: "guidance tucked behind an i button, steps easy to read"): status first,
   the address before any help, every help text behind an (i) that starts closed, numbered steps per platform, the
   level as three choices, each connection listed by name with its own Disconnect (owner only), danger zone last.
9. Theme (gate 2.2.2): every page of the pack is light unless the dashboard's saved choice (localStorage javis.theme)
   says dark, uses the dashboard's font, and no longer follows the phone's own light/dark setting.
10. Javis Sync (gate 2.2.3): the door passes its public address to Javis OS, so javis_sync_setup builds the install
   command for Claude Code / Codex without asking the AI for a URL.
11. Gemini on the web (gate 2.3.0, reported 14/12/2026: "The Google redirect URL was rejected by the server"): the six
   callback addresses Gemini registers in one request are accepted, and only that shape on Google's redirect hosts
   (not any other id there); a client that asks for client_secret_post gets a secret, stored hashed, and must send
   it at the token door (form or Basic header), for the code and for every refresh; public clients are unchanged.
"""
import _paths  # noqa: F401
from _paths import PACK, STORE

import asyncio
import base64
import hashlib
import io
import json
import os
import secrets
import tempfile
import zipfile
from pathlib import Path

os.environ["JAVIS_STATE_DIR"] = tempfile.mkdtemp(prefix="javis-gate-store-")
os.environ["JAVIS_REQUIRE_LOGIN"] = "1"
os.environ["JAVIS_API_STREAM_TOOLS"] = "0"

from fastapi.testclient import TestClient   # noqa: E402
import config as cfg   # noqa: E402
import main            # noqa: E402
import engine          # noqa: E402
import pack_install    # noqa: E402
import plugins_host    # noqa: E402
from config import STATE_DIR  # noqa: E402

_fails = []


def check(name, cond, more=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{more}]" if more and not cond else ""))
    if not cond:
        _fails.append(name)


def zip_dir(d: Path) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for f in sorted(d.rglob("*")):
            if f.is_file() and "__pycache__" not in f.parts:
                z.writestr(f.relative_to(d).as_posix(), f.read_bytes())
    return b.getvalue()


def install(data: bytes):
    s = pack_install.soi(data, "pack.zip")
    assert s.get("ok"), s
    r = pack_install.cai(s["staging_id"], s["sha256"], enable=True)
    assert r.get("ok"), r
    plugins_host.invalidate()
    return s, r


# ---- fake model behind Javis: answers "DONE: <last line of the owner's message>" ----
class _Resp:
    def __init__(self, data):
        self.status_code, self._data, self.text, self.headers = 200, data, json.dumps(data), {}

    def json(self):
        return self._data


class _FakeClient:
    def __init__(self, *a, **kw):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, headers=None, json=None):
        msgs = (json or {}).get("messages") or []
        last = next((m.get("content") for m in reversed(msgs) if m.get("role") == "user"), "")
        line = str(last or "").strip().splitlines()[-1] if str(last or "").strip() else ""
        return _Resp({"choices": [{"message": {"content": "DONE: " + line[:120]}}],
                      "usage": {"prompt_tokens": 1, "completion_tokens": 1}})


main._chat_provider = lambda _cfg: ("openrouter", "api", "test-key", "test-model")
main._reasoning_level = lambda _cfg: "off"
main.usage_store.record = lambda *a, **k: None
engine.httpx.AsyncClient = _FakeClient

_s = cfg.read_settings()
_s["auth"] = {"username": "admin", **dict(zip(("password_hash", "salt"), cfg.hash_password("matkhau123")))}
_s.setdefault("domain", {})["custom"] = "javis.example.com"
cfg.write_settings(_s)

# ============================================================
# 4a. Old pack first (1.x, as a user has it today), with a token issued before the update
# ============================================================
OLD = Path(tempfile.mkdtemp(prefix="old-gate-"))
(OLD / "plugins" / "javis-trong-chatgpt").mkdir(parents=True)
(OLD / "javis-pack.yaml").write_text(
    "format: javis-pack\nspec: 1\nid: javis.javis-trong-chatgpt\nversion: 1.0.0\nname: Javis trong ChatGPT\n"
    "provides:\n  plugins:\n    - plugins/javis-trong-chatgpt\n", encoding="utf-8")
src = (PACK / "plugins" / "javis-gate" / "plugin.py").read_text(encoding="utf-8")
(OLD / "plugins" / "javis-trong-chatgpt" / "plugin.py").write_text(src, encoding="utf-8")
(OLD / "plugins" / "javis-trong-chatgpt" / "plugin.yaml").write_text(
    "name: Javis trong ChatGPT\nslug: javis-trong-chatgpt\nversion: 1.0.0\nenabled: true\nmin_mode: readonly\n",
    encoding="utf-8")
install(zip_dir(OLD))
old_data = STATE_DIR / "plugin-data" / "javis-trong-chatgpt"
old_data.mkdir(parents=True, exist_ok=True)
old_token = secrets.token_urlsafe(32)
h = hashlib.sha256(old_token.encode()).hexdigest()
import time  # noqa: E402
(old_data / "kho.json").write_text(json.dumps({
    "clients": {"chatgpt-x": {"id": "chatgpt-x", "ten": "ChatGPT", "redirect_uris": ["https://chatgpt.com/cb"],
                              "tao": time.time()}},
    "tokens": {h: {"loai": "access", "client": "chatgpt-x", "ho": "f1", "het": time.time() + 3600}},
    "yeu_cau": {}, "ma": {}}), encoding="utf-8")

# ---- 4b. update to javis.gate from this repo ----
s, r = install(zip_dir(PACK))
check("installing javis.gate replaces the old pack", r.get("replaced") == ["javis.javis-trong-chatgpt"], r)
check("old plugin data (tokens) moved to javis-gate", (STATE_DIR / "plugin-data" / "javis-gate" / "kho.json").is_file())

stranger = TestClient(main.app)
owner = TestClient(main.app)
check("owner logs in", owner.post("/auth/login", data={"username": "admin", "password": "matkhau123"}).json().get("ok"))
HDR = {"Origin": "https://chatgpt.com"}


def rpc(client, path, method, params=None, token="", n=1):
    r = client.post(path, json={"jsonrpc": "2.0", "id": n, "method": method, "params": params or {}},
                    headers={"Authorization": f"Bearer {token}", **HDR})
    return r


r = rpc(stranger, "/ext/javis-trong-chatgpt/mcp", "tools/list", token=old_token)
check("token from before the update still works on the OLD address", r.status_code == 200
      and "javis_chat_find" in r.text, r.status_code)
r = stranger.get("/.well-known/oauth-protected-resource/ext/javis-trong-chatgpt/mcp")
check("discovery on the old address answers with the old resource",
      r.status_code == 200 and r.json().get("resource", "").endswith("/ext/javis-trong-chatgpt/mcp"), r.text[:200])
r = stranger.get("/.well-known/oauth-protected-resource/ext/javis-gate/mcp")
check("discovery on the new address answers with the new resource",
      r.status_code == 200 and r.json().get("resource", "").endswith("/ext/javis-gate/mcp"), r.text[:200])

# ============================================================
# 1. Redirects
# ============================================================
import importlib.util  # noqa: E402
spec = importlib.util.spec_from_file_location("gate_plugin", PACK / "plugins" / "javis-gate" / "plugin.py")
G = importlib.util.module_from_spec(spec)
spec.loader.exec_module(G)
for uri, ok in (("https://claude.ai/api/mcp/auth_callback", True), ("https://claude.com/api/mcp/auth_callback", True),
                ("https://chatgpt.com/connector_platform_oauth_redirect", True), ("http://localhost:33418/callback", True),
                ("http://127.0.0.1:5000/cb", True), ("http://claude.ai/cb", False), ("https://evil.example/cb", False),
                ("https://claude.ai.evil.example/cb", False), ("javascript:alert(1)", False)):
    check(f"redirect {uri} -> {'allowed' if ok else 'refused'}", G.redirect_hop_le(uri) is ok)
check("AI name from client_name", G.ten_ai("Claude") == "Claude" and G.ten_ai("ChatGPT Connector") == "ChatGPT"
      and G.ten_ai("claude-code") == "Claude")

# ============================================================
# Full OAuth with Claude's callback
# ============================================================
CB = "https://claude.ai/api/mcp/auth_callback"
r = stranger.post("/ext/javis-gate/oauth/register", json={"client_name": "Claude", "redirect_uris": [CB]}, headers=HDR)
check("Claude registers itself (RFC 7591)", r.status_code == 201, r.text[:200])
cid = r.json().get("client_id", "")
ver = secrets.token_urlsafe(48)
ch = base64.urlsafe_b64encode(hashlib.sha256(ver.encode()).digest()).decode().rstrip("=")
q = {"client_id": cid, "redirect_uri": CB, "response_type": "code", "state": "st1",
     "code_challenge": ch, "code_challenge_method": "S256"}
r = owner.get("/ext/javis-gate/oauth/authorize", params=q)
check("consent page names Claude", r.status_code == 200 and "Cho phép Claude dùng Javis?" in r.text, r.text[:300])
yid = r.text.split('name="yeu_cau" value="', 1)[1].split('"', 1)[0]
r = owner.post("/ext/javis-gate/oauth/authorize", data={"yeu_cau": yid, "hanh_dong": "cho_phep"},
               headers={"Origin": "http://testserver"}, follow_redirects=False)
check("allow sends the code back to Claude", r.status_code == 302 and r.headers["location"].startswith(CB), r.text[:200])
code = r.headers["location"].split("code=", 1)[1].split("&", 1)[0]
r = stranger.post("/ext/javis-gate/oauth/token", data={"grant_type": "authorization_code", "code": code,
                                                       "code_verifier": ver, "client_id": cid, "redirect_uri": CB},
                  headers=HDR)
check("token exchange", r.status_code == 200 and r.json().get("access_token"), r.text[:200])
tok = r.json()["access_token"]

# ============================================================
# 2. Tools on the Gate
# ============================================================
names = [t["name"] for t in rpc(stranger, "/ext/javis-gate/mcp", "tools/list", token=tok).json()["result"]["tools"]]
check("Full access lists the four chat tools",
      all(n in names for n in ("javis_chat_find", "javis_chat_read", "javis_chat_send", "javis_chat_result")))
plugin_ctx = next(lp.ctx for lp in plugins_host._plugin_http() if lp.slug == "javis-gate")
G.dat_muc_quyen(plugin_ctx, "suggest")
names = [t["name"] for t in rpc(stranger, "/ext/javis-gate/mcp", "tools/list", token=tok).json()["result"]["tools"]]
check("Read-only level: no javis_chat_send, find and read stay", "javis_chat_send" not in names
      and "javis_chat_find" in names)
G.dat_muc_quyen(plugin_ctx, "full")

# ============================================================
# 3. Post into a chat
# ============================================================
ss = main.get_store()
sid = ss.create_session(brain="brain", engine="test", model="test", title="Viết Web")
ss.append_message(sid, "user", "Làm trang web giúp anh")
ss.append_message(sid, "assistant", "Đã dựng bản nháp.")
r = rpc(stranger, "/ext/javis-gate/mcp", "tools/call", {"name": "javis_chat_find", "arguments": {"query": "viet web"}},
        token=tok)
check("find the 'Viết Web' chat", sid in r.json()["result"]["content"][0]["text"])
r = rpc(stranger, "/ext/javis-gate/mcp", "tools/call",
        {"name": "javis_chat_send", "arguments": {"id": sid, "message": "Anh duyệt phương án 2. Làm trang giỏ hàng.",
                                                  "wait_seconds": 15}}, token=tok)
txt = r.json()["result"]["content"][0]["text"]
out = json.loads(txt) if not txt.startswith("ERROR") else {}
check("send: Javis answers in the same call", (out.get("result") or {}).get("status") == "done"
      and "trang giỏ hàng" in (out.get("result") or {}).get("answer", ""), txt[:300])
last_user = [m for m in ss.get_messages(sid) if m["role"] == "user"][-1]["content"]
check("the stored message says it came from Claude", last_user.startswith("[GỬI QUA JAVIS GATE: Claude."),
      last_user[:80])

# ============================================================
# 5. Notes (Javis 0.441.0): the outside AI saves what the owner decided, Javis runs nothing
# ============================================================
import chat_bridge  # noqa: E402
if "javis_chat_note" in chat_bridge.TOOLS:
    r = rpc(stranger, "/ext/javis-gate/mcp", "tools/call",
            {"name": "javis_chat_note", "arguments": {"title": "Tet plan", "asked": "Run ads for Tet?",
                                                      "decided": "Plan 2, 5M a week"}}, token=tok)
    txt = r.json()["result"]["content"][0]["text"]
    out = json.loads(txt) if not txt.startswith("ERROR") else {}
    check("note: saved into its own 'Từ Claude: <title>' chat", out.get("title") == "Từ Claude: Tet plan", txt[:200])
    msgs = ss.get_messages(out.get("id", "")) if out.get("id") else []
    check("note: the owner's decision is in Javis", any("Plan 2" in (m.get("content") or "") for m in msgs))
else:
    print("skip notes: this Javis OS is older than 0.441.0")

# ============================================================
# 6. Model and effort, and unread results (javis.gate 2.2.0 on a Javis OS that has them)
# ============================================================
if "javis_chat_models" in chat_bridge.TOOLS:
    SEEN = []
    _post = _FakeClient.post

    async def _post_seen(self, url, headers=None, json=None):
        SEEN.append({"model": (json or {}).get("model"), "reasoning": (json or {}).get("reasoning")})
        return await _post(self, url, headers=headers, json=json)
    _FakeClient.post = _post_seen
    cfg.update_settings({"model": {"openrouter_key": "test-key", "catalog": {"openrouter": ["test-model", "model-b"]}}})

    def call(name, args):
        r = rpc(stranger, "/ext/javis-gate/mcp", "tools/call", {"name": name, "arguments": args}, token=tok)
        return r.json()["result"]["content"][0]["text"]

    txt = call("javis_chat_models", {"id": sid})
    check("javis_chat_models through the gate lists the connected models", "model-b" in txt, txt[:200])
    txt = call("javis_chat_send", {"id": sid, "message": "Viết lại trang chủ.", "model": "openrouter/model-b",
                                   "effort": "high", "wait_seconds": 15})
    out = json.loads(txt) if not txt.startswith("ERROR") else {}
    check("send with model + effort through the gate: answered", (out.get("result") or {}).get("status") == "done",
          txt[:300])
    row = ss.get_session(sid)
    check("the chat is pinned to the model the outside AI picked",
          row.get("pinned_provider") == "openrouter" and row.get("pinned_model") == "model-b", row)
    check("that turn ran on it, at that effort", SEEN and SEEN[-1] == {"model": "model-b", "reasoning": {"effort": "high"}},
          SEEN[-1:])
    # A turn left running after the request ends does not go on under TestClient (its event loop closes with the
    # request), so the unread-result path itself is locked in Javis OS (tests/python/test_javis_gate_model_notice.py).
    # Here: the tool answers through this pack's door, and a result the AI already waited for is not handed over again.
    txt = call("javis_chat_updates", {})
    check("javis_chat_updates answers through the gate, nothing unread after a send it waited for",
          not txt.startswith("ERROR") and json.loads(txt).get("items") == [], txt[:300])
    _FakeClient.post = _post
    r = owner.get("/ext/javis-gate/oauth/authorize", params={**q, "state": "st2"})
    check("consent page says the AI may pick the model and effort", "chọn cả model" in r.text, r.text[:300])
else:
    print("skip model/effort: this Javis OS has no javis_chat_models yet")

# ============================================================
# 6b. Javis Sync (gate 2.2.3 on a Javis OS that has javis_sync_setup): connecting Gate is the whole setup
# ============================================================
if "javis_sync_setup" in chat_bridge.TOOLS:
    r = rpc(stranger, "/ext/javis-gate/mcp", "initialize", {"protocolVersion": "2025-06-18"}, token=tok)
    ins = (r.json().get("result") or {}).get("instructions") or ""
    check("initialize through this door tells a coding agent to offer Javis Sync", "javis_sync_setup" in ins, ins[:200])
    r = rpc(stranger, "/ext/javis-gate/mcp", "tools/call", {"name": "javis_sync_setup", "arguments": {}}, token=tok)
    txt = r.json()["result"]["content"][0]["text"]
    out = json.loads(txt) if not txt.startswith("ERROR") else {}
    base = (cfg.read_settings().get("domain") or {}).get("custom") or ""
    base = f"https://{base}" if base else "http://testserver"
    check("javis_sync_setup takes this door's public address, the AI never has to ask",
          f"--url {base} --token jvs_" in out.get("command", ""), txt[:300])
else:
    print("skip Javis Sync: this Javis OS has no javis_sync_setup yet")

# ============================================================
# 7. Other AI tools: owner-allowed addresses and personal keys
# ============================================================
check("names of other AIs", G.ten_ai("Gemini CLI") == "Gemini" and G.ten_ai("Mistral Le Chat") == "Le Chat"
      and G.ten_ai("Codex (OpenAI)") == "Codex" and G.ten_ai("GitHub Copilot") == "Copilot"
      and G.ten_ai("Máy  của tôi") == "Máy của tôi")
for uri, want in (("https://chat.mistral.ai/oauth/cb", "https://chat.mistral.ai"),
                  ("cursor://anysphere.cursor-mcp/oauth/callback", "cursor://anysphere.cursor-mcp"),
                  ("http://chat.mistral.ai/cb", ""), ("javascript://x.com/%0aalert(1)", ""),
                  ("http://localhost:3000/cb", ""), ("data://x/y", "")):
    check(f"origin of {uri} -> {want or 'refused'}", G.goc_uri(uri) == want, G.goc_uri(uri))
OWN = {"Origin": "http://testserver"}
LC = "https://chat.mistral.ai/connectors/oauth/callback"
r = stranger.post("/ext/javis-gate/oauth/register", json={"client_name": "Le Chat", "redirect_uris": [LC]}, headers=HDR)
check("unknown web tool: refused at registration", r.status_code == 400 and "Javis Gate page" in r.text, r.text[:200])
page = owner.get("/ext/javis-gate/").text
check("the owner's page lists it as asking to connect", "https://chat.mistral.ai" in page and "Le Chat" in page)
r = stranger.post("/ext/javis-gate/nguon", json={"goc": "https://chat.mistral.ai", "cho": True}, headers=OWN)
check("a stranger cannot allow an address", r.status_code in (401, 403), r.status_code)
r = owner.post("/ext/javis-gate/nguon", json={"goc": "http://chat.mistral.ai", "cho": True}, headers=OWN)
check("the owner cannot allow plain http", r.status_code == 400, r.text[:200])
r = owner.post("/ext/javis-gate/nguon", json={"goc": "https://chat.mistral.ai", "cho": True}, headers=OWN)
check("the owner allows it", r.status_code == 200 and r.json().get("ok"), r.text[:200])
check("it leaves the asking list", "data-cho=\"1\"" not in owner.get("/ext/javis-gate/").text)
r = stranger.post("/ext/javis-gate/oauth/register", json={"client_name": "Le Chat", "redirect_uris": [LC]}, headers=HDR)
check("then the tool registers", r.status_code == 201, r.text[:200])
lc_id = r.json().get("client_id", "")
ver2 = secrets.token_urlsafe(48)
ch2 = base64.urlsafe_b64encode(hashlib.sha256(ver2.encode()).digest()).decode().rstrip("=")
q2 = {"client_id": lc_id, "redirect_uri": LC, "response_type": "code", "state": "lc",
      "code_challenge": ch2, "code_challenge_method": "S256"}
r = owner.get("/ext/javis-gate/oauth/authorize", params=q2)
check("consent page names Le Chat and says the owner added this address",
      "Cho phép Le Chat dùng Javis?" in r.text and "tự cho phép thêm" in r.text, r.text[:300])
yid = r.text.split('name="yeu_cau" value="', 1)[1].split('"', 1)[0]
r = owner.post("/ext/javis-gate/oauth/authorize", data={"yeu_cau": yid, "hanh_dong": "cho_phep"}, headers=OWN,
               follow_redirects=False)
code2 = r.headers.get("location", "").split("code=", 1)[-1].split("&", 1)[0]
r = stranger.post("/ext/javis-gate/oauth/token", data={"grant_type": "authorization_code", "code": code2,
                                                       "code_verifier": ver2, "client_id": lc_id, "redirect_uri": LC},
                  headers=HDR)
check("Le Chat gets its token", r.status_code == 200 and r.json().get("access_token"), r.text[:200])
owner.post("/ext/javis-gate/nguon", json={"goc": "https://chat.mistral.ai", "cho": False}, headers=OWN)
r = owner.get("/ext/javis-gate/oauth/authorize", params=q2)
check("after the owner removes the address, a new consent is refused", "không còn được cho phép" in r.text, r.text[:300])
CUR = "cursor://anysphere.cursor-mcp/oauth/callback"
r = stranger.post("/ext/javis-gate/oauth/register", json={"client_name": "Cursor", "redirect_uris": [CUR]}, headers=HDR)
check("an app scheme (cursor://) waits for the owner too", r.status_code == 400
      and "cursor://anysphere.cursor-mcp" in owner.get("/ext/javis-gate/").text)
owner.post("/ext/javis-gate/nguon", json={"goc": "cursor://anysphere.cursor-mcp", "cho": True}, headers=OWN)
r = stranger.post("/ext/javis-gate/oauth/register", json={"client_name": "Cursor", "redirect_uris": [CUR]}, headers=HDR)
check("and registers once allowed", r.status_code == 201, r.text[:200])

r = stranger.post("/ext/javis-gate/khoa", json={"ten": "n8n"}, headers=OWN)
check("a stranger cannot make a key", r.status_code in (401, 403), r.status_code)
check("a key needs a name", owner.post("/ext/javis-gate/khoa", json={"ten": "  "}, headers=OWN).status_code == 400)
r = owner.post("/ext/javis-gate/khoa", json={"ten": "n8n"}, headers=OWN)
key = r.json().get("khoa", "")
check("the owner makes a key for n8n", r.status_code == 200 and key.startswith("jg_"), r.text[:200])
page = owner.get("/ext/javis-gate/").text
check("the page lists the key by name, never the key itself", "n8n" in page and key not in page)
kho = (STATE_DIR / "plugin-data" / "javis-gate" / "kho.json").read_text(encoding="utf-8")
check("the key is stored hashed only", key not in kho and hashlib.sha256(key.encode()).hexdigest() in kho)
r = rpc(stranger, "/ext/javis-gate/mcp", "tools/list", token=key)
check("the key opens the gate", r.status_code == 200 and "javis_chat_find" in r.text, r.status_code)
r = rpc(stranger, "/ext/javis-gate/mcp", "tools/call",
        {"name": "javis_chat_send", "arguments": {"id": sid, "message": "Gửi từ n8n.", "wait_seconds": 15}}, token=key)
last_user = [m for m in ss.get_messages(sid) if m["role"] == "user"][-1]["content"]
check("its messages carry the key's name as the source", last_user.startswith("[GỬI QUA JAVIS GATE: n8n."),
      last_user[:80])
check("a made-up jg_ key is refused", rpc(stranger, "/ext/javis-gate/mcp", "tools/list",
                                          token="jg_" + secrets.token_urlsafe(32)).status_code == 401)
kid = next(k["id"] for k in G.ds_khoa_rieng(plugin_ctx) if k["ten"] == "n8n")
check("revoke", owner.post("/ext/javis-gate/khoa-xoa", json={"id": kid}, headers=OWN).json().get("ok"))
check("a revoked key is refused at once", rpc(stranger, "/ext/javis-gate/mcp", "tools/list", token=key).status_code == 401)
key2 = owner.post("/ext/javis-gate/khoa", json={"ten": "Script"}, headers=OWN).json().get("khoa", "")
owner.post("/ext/javis-gate/ngat", json={}, headers=OWN)
check("'disconnect all' also kills personal keys",
      rpc(stranger, "/ext/javis-gate/mcp", "tools/list", token=key2).status_code == 401)

# ============================================================
# 8. The pack's page: help behind (i), steps, per-connection disconnect
# ============================================================
def oauth(name, cb):
    cid = stranger.post("/ext/javis-gate/oauth/register", json={"client_name": name, "redirect_uris": [cb]},
                        headers=HDR).json()["client_id"]
    v = secrets.token_urlsafe(48)
    c = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).decode().rstrip("=")
    t = owner.get("/ext/javis-gate/oauth/authorize", params={"client_id": cid, "redirect_uri": cb, "response_type": "code",
                                                             "state": "x", "code_challenge": c,
                                                             "code_challenge_method": "S256"}).text
    y = t.split('name="yeu_cau" value="', 1)[1].split('"', 1)[0]
    loc = owner.post("/ext/javis-gate/oauth/authorize", data={"yeu_cau": y, "hanh_dong": "cho_phep"}, headers=OWN,
                     follow_redirects=False).headers["location"]
    return stranger.post("/ext/javis-gate/oauth/token", data={
        "grant_type": "authorization_code", "code": loc.split("code=", 1)[1].split("&", 1)[0], "code_verifier": v,
        "client_id": cid, "redirect_uri": cb}, headers=HDR).json()["access_token"]


tok_gpt = oauth("ChatGPT", "https://chatgpt.com/connector_platform_oauth_redirect")
tok_cl = oauth("Claude", CB)
page = owner.get("/ext/javis-gate/").text
i_url, i_help = page.find('id="url"'), page.find('id="i-noi"')
check("status shows first: ready to connect", "Sẵn sàng kết nối" in page and page.find("Sẵn sàng kết nối") < i_url)
check("every help text sits behind an (i) button that starts closed",
      page.count("data-i ") >= 5 and page.count('aria-expanded="false"') >= 5
      and all(f'id="{m}" hidden' in page for m in ("i-noi", "i-muc", "i-dang", "i-xin", "i-khoa")))
check("connect help: a tab per platform with numbered steps",
      all(t in page for t in ('aria-controls="tab-gpt"', 'aria-controls="tab-claude"', 'aria-controls="tab-gemini"',
                              'aria-controls="tab-khac"'))
      and page.count('<ol class="buoc">') == 4)
check("the address and its copy button come before the long lists", 0 < i_url < page.find('name="muc"'))
check("the level is three choices with the current one checked",
      page.count('name="muc"') == 3 and 'value="full" checked' in page)
check("each connection is listed by name with its own Disconnect",
      page.count("data-ngat-mot=") == 2 and "<b>ChatGPT</b>" in page and "<b>Claude</b>" in page)
check("disconnect-all sits last, styled as dangerous",
      page.find('class="nguy" id="ngat"') > page.find("data-ngat-mot="))
ho_gpt = page.split('data-ngat-mot="', 1)[1].split('"', 1)[0]
r = stranger.post("/ext/javis-gate/ngat-mot", json={"ho": ho_gpt}, headers=OWN)
check("a stranger cannot disconnect anything", r.status_code in (401, 403), r.status_code)
r = owner.post("/ext/javis-gate/ngat-mot", json={"ho": ho_gpt}, headers=OWN)
check("the owner disconnects one connection", r.status_code == 200 and r.json().get("ok"), r.text[:200])
check("that AI loses access at once", rpc(stranger, "/ext/javis-gate/mcp", "tools/list", token=tok_gpt).status_code == 401)
check("the other AI keeps working", rpc(stranger, "/ext/javis-gate/mcp", "tools/list", token=tok_cl).status_code == 200)
check("an unknown connection id is refused",
      owner.post("/ext/javis-gate/ngat-mot", json={"ho": "khong-co"}, headers=OWN).status_code == 404)
check("the list now shows one connection", owner.get("/ext/javis-gate/").text.count("data-ngat-mot=") == 1)

# ============================================================
# 9. Theme follows the dashboard, light by default (owner, 05/11/2026)
# ============================================================
for ten, html_ in (("settings page", owner.get("/ext/javis-gate/").text),
                   ("page shown before login", TestClient(main.app).get("/ext/javis-gate/oauth/authorize", params={**q, "state": "t"}).text)):
    head = html_.split("</head>", 1)[0]
    check(f"{ten}: reads the dashboard's saved theme before painting", "localStorage.getItem('javis.theme')" in head
          and head.find("javis.theme") < head.find("<style>"))
    check(f"{ten}: light by default, dark only when chosen", 'data-theme="dark"' in head
          and "setAttribute('data-theme','dark')" in head and "prefers-color-scheme" not in html_)
    check(f"{ten}: the dashboard's font", "/static/fonts/fonts.css" in head and "Be Vietnam Pro" in head)
check("the font sheet it links is public (no login needed)", TestClient(main.app).get("/static/fonts/fonts.css").status_code
      == 200)

# ============================================================
# 11. Gemini on the web: six Google callbacks in one registration, and a client secret
# ============================================================
GID = "user_bound_custom-mcp-52daa21ec0e98956d5f21956-javis_example_com"
GEM = [f"https://{h}.googleusercontent.com/{duong}/{GID}" for duong in ("r", "a")
       for h in ("oauth-redirect-sandbox", "oauth-redirect-test", "oauth-redirect")]
G_CB = "https://oauth-redirect.googleusercontent.com/r/" + GID
for uri in GEM:
    check(f"Gemini callback {uri.split('//', 1)[1][:44]}... -> allowed", G.redirect_hop_le(uri) is True)
for ten, uri in (("another product's id on the same host", "https://oauth-redirect.googleusercontent.com/r/some-actions-project"),
                 ("another path", "https://oauth-redirect.googleusercontent.com/x/" + GID),
                 ("plain http", "http://oauth-redirect.googleusercontent.com/r/" + GID),
                 ("a port", "https://oauth-redirect.googleusercontent.com:8443/r/" + GID),
                 ("userinfo", "https://a@oauth-redirect.googleusercontent.com/r/" + GID),
                 ("a query", G_CB + "?next=https://evil.example"),
                 ("a fragment", G_CB + "#x"),
                 ("a longer path", G_CB + "/../../x"),
                 ("another googleusercontent host", "https://evil.googleusercontent.com/r/" + GID),
                 ("a lookalike host", "https://oauth-redirect.googleusercontent.com.evil.example/r/" + GID)):
    check(f"Google redirect host with {ten} -> refused", G.redirect_hop_le(uri) is False)
meta = stranger.get("/.well-known/oauth-authorization-server").json()
check("metadata offers client secrets next to public clients, PKCE S256 only",
      meta.get("token_endpoint_auth_methods_supported") == ["none", "client_secret_post", "client_secret_basic"]
      and meta.get("code_challenge_methods_supported") == ["S256"], meta)
REG = "/ext/javis-gate/oauth/register"
TOK = "/ext/javis-gate/oauth/token"
gem_body = {"client_name": "Google", "redirect_uris": GEM, "response_types": ["code"],
            "grant_types": ["authorization_code", "refresh_token"], "token_endpoint_auth_method": "client_secret_post"}
r = stranger.post(REG, json={**gem_body, "redirect_uris": GEM + ["https://evil.example/cb"]}, headers=HDR)
check("Gemini's batch plus one foreign address is refused whole", r.status_code == 400, r.text[:200])
r = stranger.post(REG, json=gem_body, headers=HDR)
gem = r.json()
g_id, g_secret = gem.get("client_id", ""), gem.get("client_secret", "")
check("Gemini registers its six callbacks in one request", r.status_code == 201 and gem.get("redirect_uris") == GEM,
      r.text[:300])
check("and gets a client secret that does not expire", len(g_secret) >= 32 and gem.get("client_secret_expires_at") == 0
      and gem.get("token_endpoint_auth_method") == "client_secret_post", r.text[:300])
kho = (STATE_DIR / "plugin-data" / "javis-gate" / "kho.json").read_text(encoding="utf-8")
check("the secret is stored hashed, never raw", g_secret not in kho and hashlib.sha256(g_secret.encode()).hexdigest() in kho)
r = stranger.post(REG, json={"client_name": "Claude", "redirect_uris": [CB], "token_endpoint_auth_method": "none"},
                  headers=HDR)
check("a public client still gets no secret", r.status_code == 201 and "client_secret" not in r.json()
      and r.json().get("token_endpoint_auth_method") == "none", r.text[:200])


def gem_code():
    v = secrets.token_urlsafe(48)
    c = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).decode().rstrip("=")
    t = owner.get("/ext/javis-gate/oauth/authorize", params={
        "client_id": g_id, "redirect_uri": G_CB, "response_type": "code", "state": "g", "code_challenge": c,
        "code_challenge_method": "S256"}).text
    loc = owner.post("/ext/javis-gate/oauth/authorize", data={
        "yeu_cau": t.split('name="yeu_cau" value="', 1)[1].split('"', 1)[0], "hanh_dong": "cho_phep"}, headers=OWN,
        follow_redirects=False).headers["location"]
    return t, loc, v


t, loc, v = gem_code()
check("consent page calls it Gemini and shows Google's redirect host",
      "Cho phép Gemini dùng Javis?" in t and "oauth-redirect.googleusercontent.com" in t, t[:300])
check("allow sends the code to Google's redirect host", loc.startswith(G_CB + "?code="), loc[:120])
form = {"grant_type": "authorization_code", "code": loc.split("code=", 1)[1].split("&", 1)[0], "code_verifier": v,
        "client_id": g_id, "redirect_uri": G_CB}
r = stranger.post(TOK, data=form, headers=HDR)
check("token exchange without the secret is refused (401 invalid_client)",
      r.status_code == 401 and r.json().get("error") == "invalid_client", r.text[:200])
r = stranger.post(TOK, data={**form, "client_secret": "sai-" + g_secret}, headers=HDR)
check("a wrong secret is refused too", r.status_code == 401, r.text[:200])
r = stranger.post(TOK, data={**form, "client_secret": g_secret}, headers=HDR)
check("with the secret in the form (client_secret_post) Gemini gets its token",
      r.status_code == 200 and r.json().get("access_token"), r.text[:200])
g_tok, g_rt = r.json().get("access_token", ""), r.json().get("refresh_token", "")
check("Gemini's token lists the Javis tools",
      "javis_chat_find" in rpc(stranger, "/ext/javis-gate/mcp", "tools/list", token=g_tok).text)
check("the connection is listed as Gemini", "<b>Gemini</b>" in owner.get("/ext/javis-gate/").text)
r = stranger.post(TOK, data={"grant_type": "refresh_token", "refresh_token": g_rt, "client_id": g_id}, headers=HDR)
check("refresh without the secret is refused, and the refresh token survives", r.status_code == 401, r.text[:200])
basic = "Basic " + base64.b64encode(f"{g_id}:{g_secret}".encode()).decode()
r = stranger.post(TOK, data={"grant_type": "refresh_token", "refresh_token": g_rt},
                  headers={**HDR, "Authorization": basic})
check("refresh with the secret in a Basic header (client_secret_basic) works",
      r.status_code == 200 and r.json().get("access_token"), r.text[:200])
r = stranger.post(TOK, data={"grant_type": "refresh_token", "refresh_token": r.json().get("refresh_token", ""),
                             "client_id": "gate-khac"}, headers={**HDR, "Authorization": basic})
check("two different client ids in one request are refused", r.status_code == 400, r.text[:200])

# ---- A renewal whose answer got lost (blogminhquy/javis-os#2717) ----
def renew(token, client=g_id):
    return stranger.post(TOK, data={"grant_type": "refresh_token", "refresh_token": token, "client_id": client,
                                    "client_secret": g_secret}, headers=HDR)


def store():
    return next(p for p in Path(os.environ["JAVIS_STATE_DIR"]).rglob("kho.json") if "javis-gate" in str(p))


def lists_tools(token):
    return "javis_chat_find" in rpc(stranger, "/ext/javis-gate/mcp", "tools/list", token=token).text


def connect_again():
    """A new Gemini connection, straight through the pack's own token door: (access, refresh)."""
    kho = json.loads(store().read_text(encoding="utf-8"))
    ho, old = "f-" + str(len(kho["tokens"])), "r-" + str(len(kho["tokens"]))
    kho["tokens"][hashlib.sha256(old.encode()).hexdigest()] = {"loai": "refresh", "client": g_id, "ho": ho,
                                                               "het": time.time() + 9999}
    store().write_text(json.dumps(kho), encoding="utf-8")
    return ho, old


ho, first = connect_again()
r = renew(first)
check("a token now lasts 12 hours", r.status_code == 200 and r.json().get("expires_in") == 12 * 3600, r.text[:200])
lost = r.json()
r = renew(first)
check("the same renewal asked again at once (the answer got lost) still works",
      r.status_code == 200 and lists_tools(r.json().get("access_token", "")), r.text[:200])
again = r.json()
check("and does not break the pair of the first answer", lists_tools(lost["access_token"]))
r = renew(lost["refresh_token"])
check("nor its next renewal", r.status_code == 200, r.text[:200])

kho = json.loads(store().read_text(encoding="utf-8"))
kho["tokens"][hashlib.sha256(first.encode()).hexdigest()]["exchanged"] -= 61
store().write_text(json.dumps(kho), encoding="utf-8")
r = renew(first)
check("a minute later a second use is a copy: refused", r.status_code == 400, r.text[:200])
check("and the whole connection is revoked", not lists_tools(again["access_token"])
      and renew(again["refresh_token"]).status_code == 400)

ho, first = connect_again()
got = renew(first).json()
kho = json.loads(store().read_text(encoding="utf-8"))
for t in kho["tokens"].values():
    if t.get("ho") == ho:
        t["thu_hoi"] = True                       # what Disconnect writes
store().write_text(json.dumps(kho), encoding="utf-8")
check("after Disconnect the grace brings nothing back", renew(first).status_code == 400
      and not lists_tools(got["access_token"]))

print()
print("ALL PASS" if not _fails else f"{len(_fails)} FAIL: {_fails}")
raise SystemExit(1 if _fails else 0)
