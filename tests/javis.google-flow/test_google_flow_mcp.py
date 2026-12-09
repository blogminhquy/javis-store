"""javis-google-flow (written by the store, mcp-nguon/javis-google-flow) against a FAKE Flow on 127.0.0.1.

    python tests/javis.google-flow/test_google_flow_mcp.py

Runs the PACKED file (mcp/javis-google-flow-<ver>.tgz) through `npx --package`, exactly as the connector does, so a
packaging mistake fails here too. Needs node/npx, no network: the package has no dependencies.

The fake speaks Flow's `batchexecute` wire as measured by the gflow-cli project (see the MCP's README): the app shell
carries the page tokens, each call is one `f.req` frame plus `at`, each reply one `wrb.fr` frame. All ids are made up.

Pinned:
  1. tools/list: the expected tools and their read / write / destructive annotations; no tool that could start a
     generation, upload or export.
  2. Cookies: only the ones a browser would send to flow.google.com leave the process (JSON export, cookies.txt and
     header string), and a download carries NO cookie.
  3. Each tool sends the app's own frame for its id, with the page token; a stale token is read again once.
  4. A project read is decoded by shape: videos, images, Trash, and rows that are not media.
  5. Delete needs the exact title; Trash and Restore send Flow's field masks and retry on the other id.
  6. Download: the signed URL is fetched fresh, checked by its first bytes, never shown; a non-media body is refused.
  7. Signed out, throttled, refused and missing-cookie cases: a clear error, no secret in any message.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

GOC = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(GOC / "tools"))
import mcp_dong_goi  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

_fails = []


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"  [{str(detail)[:500]}]"))
    if not cond:
        _fails.append(name)


def U(n):
    return f"{n:08x}-0000-4000-8000-{n:012x}"


SID = "good-sid-SECRET-0123456789"
AT = "AT-TOKEN-SECRET-xyz:1796300000000"
SIG = "SIGNATURE-SECRET-abcdef"
P1, P2, PNEW, PGONE = U(1), U(2), U(3), U(4)
W1, M1 = U(11), U(12)      # finished video
W2, M2 = U(21), U(22)      # video still rendering
IW3, IM3 = U(31), U(32)    # image, with a tile row
W4, M4 = U(41), U(42)      # video in Flow's Trash
IA5, IB5 = U(51), U(52)    # image with NO tile row: Flow knows it by the second id only
E1, X = U(61), U(62)

SEEN = []          # every batchexecute call the server received
PRINTED = []       # everything every server run wrote to stdout and stderr
FILES = []         # every file download
STATE = {"deleted": set(), "reject_at_once": False, "shell_gets": 0, "w2_polls": 0}
BASE = ""


def video_record(w, m, status, url=None, size=1234567, prompt="a red kite over the sea", failure=None):
    cell = [status] if not failure else [status, [3, failure], [failure]]
    details = [[1796300000], prompt, None, None, None, None, None, None, cell, None,
               "https://lh3.googleusercontent.com/asb/POSTER", None, None, size]
    info = [[None] * 8 + [url, None, None, None, "veo_3_1_t2v_lite"]]
    return [w, P1, m, None, None, details, None, info]


def image_record(a, b, url):
    details = [[1796200000], "a paper boat, flat colors", None, None, None, None, None, None, None, None, None, None,
               None, 443650]
    return [a, P1, b, None, None, details, [[None] * 13 + [url], None, [1024, 1024]]]


def tile(item_id, name, other, archived=None):
    return [item_id, None, None, [name, [1796300000, 5], archived, None, other, X, [1796300001, 6]], P1]


def contents_p1():
    thumb = "https://lh3.googleusercontent.com/asb/THUMB-ONLY"
    return [
        None,
        [video_record(W1, M1, 3, thumb), video_record(W2, M2, 2, None, None, "second clip"),
         image_record(IM3, IW3, f"{BASE}/file/image?Expires=9&Signature={SIG}"),
         video_record(W4, M4, 3, thumb, 99, "old clip"),
         image_record(IA5, IB5, f"{BASE}/file/image?Expires=9&Signature={SIG}")],
        [tile(M1, "Clip một", W1), tile(M2, "Clip hai", W2), tile(IW3, "Ảnh bìa", IM3),
         tile(M4, "Clip cũ", W4, True)],
        None, None,
        [[P1, E1, None, [1, "Pip", []], M1]],   # a character row: project first, not a media tile
        None, None,
    ]


def reply(rpcid, inner, source_path):
    """(payload, error_code). payload None + code = Flow's error frame."""
    if rpcid == "nzlxg":
        return [50, 3, 8, 1, None, 50, [1796342400]], None
    if rpcid == "HTrJv":
        return [[None, None, None, None, [["Veo 3.1 Lite", ["VIDEO"], True, "veo_3_1_lite", "veo-lite", None, None],
                                           ["Omni 1.1 Flash", ["VIDEO"], True, "omni_1_1", "omni", None, "2026-12-05"]]]], None
    if rpcid == "UpteDb":
        return [[[P1, ["Phim A", None, [1796300000]]], [P2, ["Phim B", None, [1795000000]]]]], None
    if rpcid == "ngNC2":
        pid = inner[0].rsplit("/", 1)[-1]
        if pid in STATE["deleted"] or pid == PGONE:
            return None, 5
        return [pid, [{P1: "Phim A", P2: "Phim B"}.get(pid, "Mới")]], None
    if rpcid == "jHPbke":
        return [PNEW, [inner[1][1][0]]], None
    if rpcid == "o8DA4":
        return [inner[1][0]], None
    if rpcid == "QI2zvc":
        STATE["deleted"].add(inner[0].rsplit("/", 1)[-1])
        return [], None
    if rpcid == "Zzl0ze":
        pid = inner[0].rsplit("/", 1)[-1]
        return (contents_p1(), None) if pid == P1 else ([None, None, None, None, None, None, None, None], None)
    if rpcid == "as29s":
        if inner[0] == W1:
            return video_record(W1, M1, 3, f"{BASE}/file/video?Expires=9&Signature={SIG}"), None
        if inner[0] == W4:
            return video_record(W4, M4, 3, f"{BASE}/file/html?Expires=9&Signature={SIG}"), None
        if inner[0] == W2:
            STATE["w2_polls"] += 1
            done = STATE["w2_polls"] >= 2
            return video_record(W2, M2, 3 if done else 2, f"{BASE}/file/video?Signature={SIG}" if done else None), None
        return None, 5
    if rpcid == "pGCYOe":
        row = inner[0][0]
        item = row[0]
        if item in (IM3, IA5):          # Flow does not know an image by this id
            return None, 5
        archived = row[3] == [None, None, 1]
        return [[[item, None, None, ["Clip một", [1, 2], True if archived else None, None, W1, X, [1, 2]], row[4]]]], None
    return None, 12


class Fake(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="text/plain", extra=None):
        b = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        u = urlparse(self.path)
        cookie = self.headers.get("Cookie") or ""
        if u.path == "/":
            STATE["shell_gets"] += 1
            if f"SID={SID}" in cookie or "SID=throttled-sid-000000" in cookie:
                return self._send(200, '<html><script>window.WIZ_global_data = {"FdrFJe":"-778899","SNlM0e":"'
                                  + AT + '","cfb2h":"boq_labs-ai-sandbox-frontend_fake_p0"};</script></html>', "text/html")
            if "SID=redirected-sid-000000" in cookie:
                return self._send(302, "", extra={"Location": "https://accounts.google.com/ServiceLogin"})
            return self._send(200, "<html>Sign in to continue</html>", "text/html")
        FILES.append({"path": u.path, "cookie": cookie, "query": u.query})
        if u.path == "/file/video":
            return self._send(200, b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 5000, "video/mp4")
        if u.path == "/file/image":
            return self._send(200, b"\x89PNG\r\n\x1a\n" + b"\x00" * 300, "image/png")
        if u.path == "/file/html":
            return self._send(200, "<html>expired</html>", "text/html")
        self._send(404, "no")

    def do_POST(self):
        u = urlparse(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(n).decode()).items()}
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        cookie = self.headers.get("Cookie") or ""
        if "SID=throttled-sid-000000" in cookie:
            SEEN.append({"rpcid": q.get("rpcids"), "throttled": True})
            return self._send(429, "slow down", extra={"Retry-After": "120"})
        if STATE["reject_at_once"]:
            STATE["reject_at_once"] = False
            return self._send(400, "bad at")
        if form.get("at") != AT:
            return self._send(400, "bad at")
        outer = json.loads(form["f.req"])
        rpcid, inner = outer[0][0][0], json.loads(outer[0][0][1])
        SEEN.append({"rpcid": rpcid, "q": q, "inner": inner, "cookie": cookie, "tail": outer[0][0][2:],
                     "same_domain": self.headers.get("X-Same-Domain"), "origin": self.headers.get("Origin"),
                     "path": u.path})
        payload, code = reply(rpcid, inner, q.get("source-path"))
        if code is not None:
            frame = ["wrb.fr", rpcid, None, None, None,
                     [code, None, [["type.googleapis.com/google.rpc.ErrorInfo", ["NOT_FOUND"]]]], "generic"]
        else:
            frame = ["wrb.fr", rpcid, json.dumps(payload), None, None, None, "generic"]
        line = json.dumps([frame, ["di", 12], ["af.httprm", 11, "-1", 3]])
        self._send(200, ")]}'\n\n" + str(len(line)) + "\n" + line + "\n25\n[[\"e\",4,null,null,123]]\n", "application/json")


srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_port}"

m = next(x for x in mcp_dong_goi.doc_nguon() if x["ten"] == "javis-google-flow")
TGZ = mcp_dong_goi.THU_MUC / mcp_dong_goi.ten_tep(m)
NPX = shutil.which("npx")
if not NPX:
    print("skipped: this machine has no npx")
    sys.exit(0)

OUT = Path(tempfile.mkdtemp(prefix="flow-test-"))
COOKIE_JSON = json.dumps([
    {"domain": ".google.com", "name": "SID", "value": SID, "path": "/"},
    {"domain": "flow.google.com", "name": "FLOWPREF", "value": "abc", "path": "/"},
    {"domain": ".youtube.com", "name": "YT", "value": "must-not-leave", "path": "/"},
    {"domain": ".evilgoogle.com", "name": "EVIL", "value": "must-not-leave", "path": "/"},
    {"domain": ".google.com", "name": "OLD", "value": "expired-one", "path": "/", "expirationDate": 1000},
    {"domain": "mail.google.com", "name": "MAIL", "value": "must-not-leave", "path": "/"},
])


def session(cookies, calls, extra=None):
    """Start the packed server, run `calls` [(name, args)] in order, return (tool list, results, stderr)."""
    env = dict(os.environ, GOOGLE_FLOW_API_BASE=BASE, GOOGLE_FLOW_DOWNLOAD_DIR=str(OUT), **(extra or {}))
    env.pop("GOOGLE_FLOW_COOKIES", None)
    if cookies is not None:
        env["GOOGLE_FLOW_COOKIES"] = cookies
    p = subprocess.Popen([NPX, "-y", f"--package={TGZ}", "javis-google-flow"], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, encoding="utf-8")
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
    for i, (name, args) in enumerate(calls):
        msgs.append({"jsonrpc": "2.0", "id": 10 + i, "method": "tools/call", "params": {"name": name, "arguments": args}})
    out, err = p.communicate("\n".join(json.dumps(x) for x in msgs) + "\n", timeout=240)
    PRINTED.append(out + err)
    res = {}
    for line in out.splitlines():
        try:
            o = json.loads(line)
        except ValueError:
            continue
        res[o.get("id")] = o
    tools = ((res.get(2) or {}).get("result") or {}).get("tools") or []
    results = []
    for i in range(len(calls)):
        r = (res.get(10 + i) or {}).get("result") or {}
        text = ((r.get("content") or [{}])[0]).get("text") or ""
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        results.append({"error": bool(r.get("isError")), "text": text, "data": data})
    return tools, results, err, out


def calls_of(rpcid):
    return [s for s in SEEN if s.get("rpcid") == rpcid]


from datetime import datetime, timezone  # noqa: E402
REFRESH_ISO = datetime.fromtimestamp(1796342400, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")

# ---- 1. tools/list -------------------------------------------------------------------------------------------------
tools, kq, err, raw = session(COOKIE_JSON, [
    ("flow_status", {}),
    ("flow_models", {}),
    ("flow_projects_list", {}),
    ("flow_project_get", {"project_id": P1}),
    ("flow_media_list", {"project_id": P1}),
    ("flow_media_list", {"project_id": P1, "include_trashed": True, "kind": "video"}),
    ("flow_media_get", {"project_id": P1, "id": M1}),
    ("flow_project_create", {"title": "Quảng cáo nước mắm"}),
    ("flow_project_rename", {"project_id": P2, "title": "Phim B (bản 2)"}),
    ("flow_project_get", {"project_id": PGONE}),
    ("flow_project_get", {"project_id": "not-an-id"}),
])
READ = {"flow_status", "flow_models", "flow_projects_list", "flow_project_get", "flow_media_list", "flow_media_get",
        "flow_media_wait"}
WRITE = {"flow_project_create", "flow_project_rename", "flow_media_download", "flow_media_restore"}
DANGER = {"flow_media_trash", "flow_project_delete"}
names = {t["name"] for t in tools}
check("13 tools with the expected names", names == READ | WRITE | DANGER, (sorted(names ^ (READ | WRITE | DANGER)), err[-300:]))
tl = {t["name"]: t for t in tools}
check("read tools carry readOnlyHint", all(tl[n]["annotations"]["readOnlyHint"] is True for n in READ & names))
check("write tools are not read-only and not destructive",
      all(tl[n]["annotations"]["readOnlyHint"] is False and tl[n]["annotations"]["destructiveHint"] is False for n in WRITE & names))
check("trash and delete carry destructiveHint", all(tl[n]["annotations"]["destructiveHint"] is True for n in DANGER & names))
check("no tool starts a generation, uploads or exports",
      not [n for n in names if any(w in n for w in ("generate", "upload", "export", "extend", "edit", "submit"))])

# Javis classifies by the connector template: every tool the server really offers must be listed there, in the group
# that matches its annotations.
con = json.loads((GOC / "packs/javis.google-flow/connectors/google-flow.json").read_text(encoding="utf-8"))
meta = con["tool_meta"]
exact = {k: {x for x in v if "*" not in x} for k, v in meta.items()}
check("connector template lists exactly the server's tools, in the same groups",
      exact["read"] == READ and exact["write"] == WRITE and exact["danger"] == DANGER,
      {k: sorted(v) for k, v in meta.items()})
check("wildcards in the template only ever add to the danger group",
      not [x for g in ("read", "write") for x in meta[g] if "*" in x] and con["default_perm"] == "readonly")
check("the connector runs the packed file this test ran",
      mcp_dong_goi.tep_tu_args(con["args"]) == TGZ.name, con["args"])
check("the connector's validate tool is a read tool", con["validate"]["tool"] in READ)

# ---- 2. cookies ----------------------------------------------------------------------------------------------------
c0 = (calls_of("nzlxg") or [{}])[0].get("cookie", "")
check("flow.google.com gets the google.com and flow.google.com cookies", f"SID={SID}" in c0 and "FLOWPREF=abc" in c0, c0)
check("cookies of other sites, sibling hosts and expired cookies never leave",
      not any(x in c0 for x in ("must-not-leave", "expired-one", "YT=", "EVIL=", "MAIL=")), c0)

# ---- 3. frames -----------------------------------------------------------------------------------------------------
check("every call went to the batchexecute path with X-Same-Domain and the Flow origin",
      all(s["path"] == "/_/AiSandboxAngularFrontend/data/batchexecute" and s["same_domain"] == "1"
          and s["origin"] == "https://flow.google.com" and s["tail"] == [None, "generic"] for s in SEEN), SEEN[:1])
check("every call carries the build label, session id and a request id",
      all(s["q"].get("bl") == "boq_labs-ai-sandbox-frontend_fake_p0" and s["q"].get("f.sid") == "-778899"
          and s["q"].get("_reqid", "").isdigit() and s["q"].get("rt") == "c" for s in SEEN), SEEN[0]["q"])
check("the app shell is read once per session, not once per call", STATE["shell_gets"] == 1, STATE["shell_gets"])
check("status: credits and refresh time", kq[0]["data"] and kq[0]["data"]["signed_in"] is True
      and kq[0]["data"]["credits"] == 50 and kq[0]["data"]["credits_refresh_at"] == REFRESH_ISO
      and calls_of("nzlxg")[0]["inner"] == [], kq[0])
check("status tells the model generation is not done here", "cannot start a generation" in (kq[0]["data"] or {}).get("note", ""))
check("models: names, keys and a retirement date",
      kq[1]["data"] and [x["key"] for x in kq[1]["data"]["models"]] == ["veo_3_1_lite", "omni_1_1"]
      and kq[1]["data"]["models"][1]["retires_on"] == "2026-12-05", kq[1])
check("project list: the app's own frame, two projects with addresses",
      calls_of("UpteDb")[0]["inner"] == ["projects/*", 21, None, None, None, None, [1]]
      and [p["title"] for p in kq[2]["data"]["projects"]] == ["Phim A", "Phim B"]
      and kq[2]["data"]["projects"][0]["url"] == f"https://flow.google.com/project/{P1}", kq[2])
g = [s for s in calls_of("ngNC2") if s["inner"] == [f"tools/PINHOLE/projects/{P1}"]]
check("project read: frame and source path", g and g[0]["q"].get("source-path") == f"/project/{P1}"
      and kq[3]["data"]["title"] == "Phim A", kq[3])
cr = calls_of("jHPbke")[0]
check("create: the app's frame with the title, returns the new id",
      cr["inner"] == ["projects/*", [None, ["Quảng cáo nước mắm"]], [None, 22]] and kq[7]["data"]["project_id"] == PNEW
      and kq[7]["data"]["created"] is True, (cr, kq[7]))
rn = calls_of("o8DA4")[0]
check("rename: frame with the project_title field mask",
      rn["inner"] == [f"projects/{P2}", ["Phim B (bản 2)"], [["project_title"]], [None, 22]]
      and kq[8]["data"]["title"] == "Phim B (bản 2)", (rn, kq[8]))
check("a missing project is a clear error", kq[9]["error"] and "No such project" in kq[9]["text"], kq[9])
check("a malformed id is refused before any request", kq[10]["error"] and "UUID" in kq[10]["text"]
      and not [s for s in SEEN if "not-an-id" in json.dumps(s.get("inner"))], kq[10])

# ---- 4. project read decoded by shape ------------------------------------------------------------------------------
ml = kq[4]["data"]
by = {x["id"]: x for x in (ml or {}).get("media", [])}
check("media list: frame and source path", calls_of("Zzl0ze")[0]["inner"] == [f"projects/{P1}", None, None, None, [1]]
      and calls_of("Zzl0ze")[0]["q"].get("source-path") == f"/project/{P1}")
check("media list: 4 live items, Trash hidden, the character row is not media",
      ml and set(by) == {M1, M2, IW3, IA5} and ml["total_in_project"] == 5, ml)
check("a video is keyed by its media id, with status, title, model and size",
      by.get(M1, {}).get("kind") == "video" and by[M1]["status"] == "done" and by[M1]["title"] == "Clip một"
      and by[M1]["model"] == "veo_3_1_t2v_lite" and by[M1]["size_bytes"] == 1234567
      and by[M1]["prompt"] == "a red kite over the sea", by.get(M1))
check("a rendering video reads as running", by.get(M2, {}).get("status") == "running", by.get(M2))
check("an image is keyed by the tile's id and reads as done", by.get(IW3, {}).get("kind") == "image"
      and by[IW3]["status"] == "done" and by[IW3]["title"] == "Ảnh bìa", by.get(IW3))
tr = kq[5]["data"]
check("include_trashed + kind=video lists the trashed clip, flagged",
      tr and {x["id"]: x["trashed"] for x in tr["media"]} == {M1: False, M2: False, M4: True}, tr)
check("no list or state ever shows a signed URL or a thumbnail URL",
      not any("http" in json.dumps(k["data"]).replace("https://flow.google.com/project/", "") for k in (kq[4], kq[5], kq[6])), kq[6])
check("media get asks Flow for the fresh state by workflow id",
      [W1] in [s["inner"] for s in calls_of("as29s")] and kq[6]["data"]["downloadable"] is True, kq[6])

# ---- stale page token: one fresh read, one more send ---------------------------------------------------------------
SEEN.clear()
STATE["reject_at_once"] = True
STATE["shell_gets"] = 0
_, kq, err, _ = session(COOKIE_JSON, [("flow_status", {})])
check("a refused page token is read again once and the call goes through",
      not kq[0]["error"] and kq[0]["data"]["credits"] == 50 and STATE["shell_gets"] == 2, (kq[0], STATE["shell_gets"]))

# ---- 5. delete, trash, restore -------------------------------------------------------------------------------------
SEEN.clear()
_, kq, err, _ = session(COOKIE_JSON, [
    ("flow_project_delete", {"project_id": P2, "confirm_title": "Phim A"}),
    ("flow_project_delete", {"project_id": P2, "confirm_title": ""}),
])
check("delete with the wrong or empty title is refused and nothing is deleted",
      all(k["error"] and "confirm_title does not match" in k["text"] for k in kq) and not calls_of("QI2zvc")
      and P2 not in STATE["deleted"], kq)
_, kq, err, _ = session(COOKIE_JSON, [("flow_project_delete", {"project_id": P2, "confirm_title": "Phim B"})])
check("delete with the exact title sends the frame and confirms the project is gone",
      not kq[0]["error"] and kq[0]["data"]["deleted"] is True and calls_of("QI2zvc")[0]["inner"] == [f"projects/{P2}"], kq[0])

SEEN.clear()
_, kq, err, _ = session(COOKIE_JSON, [
    ("flow_media_trash", {"project_id": P1, "id": M1}),
    ("flow_media_restore", {"project_id": P1, "id": M4}),
    ("flow_media_trash", {"project_id": P1, "id": W1}),
    ("flow_media_trash", {"project_id": P1, "id": M4}),
    ("flow_media_trash", {"project_id": P1, "id": IA5}),
    ("flow_media_trash", {"project_id": P1, "id": U(999)}),
])
ar = [s["inner"] for s in calls_of("pGCYOe")]
check("trash: Flow's frame with the metadata.archived mask",
      [[[M1, None, None, [None, None, 1], P1]], [["metadata.archived"]]] in ar and kq[0]["data"]["trashed"] is True, (ar, kq[0]))
check("restore: Flow's frame with both masks",
      [[[M4, "", None, [], P1]], [["metadata.archived", "collection_id"]]] in ar and kq[1]["data"]["trashed"] is False, (ar, kq[1]))
check("an item named by its other id resolves to the id Flow keys it by", kq[2]["data"]["id"] == M1, kq[2])
check("trashing what is already in Trash sends nothing", kq[3]["data"]["note"].startswith("Already")
      and not [x for x in ar if x[0][0][0] == M4 and x[0][0][3] == [None, None, 1]], kq[3])
check("an image Flow knows by its other id: not-found on the first, sent again with the second",
      [x[0][0][0] for x in ar if x[0][0][0] in (IA5, IB5)] == [IA5, IB5] and not kq[4]["error"], (ar, kq[4]))
check("an id that is not in the project is refused before any write", kq[5]["error"] and "flow_media_list" in kq[5]["text"], kq[5])

# ---- 6. download ---------------------------------------------------------------------------------------------------
SEEN.clear()
FILES.clear()
_, kq, err, _ = session(COOKIE_JSON, [
    ("flow_media_download", {"project_id": P1, "id": M1}),
    ("flow_media_download", {"project_id": P1, "id": M1, "filename": "../../etc/passwd.sh"}),
    ("flow_media_download", {"project_id": P1, "id": IW3}),
    ("flow_media_download", {"project_id": P1, "id": M2}),
    ("flow_media_download", {"project_id": P1, "id": M4}),
    ("flow_media_download", {"project_id": P1, "id": M1, "save_dir": "relative/dir"}),
])
d0 = kq[0]["data"] or {}
check("video download: saved as mp4 under the download folder, named after the item",
      d0.get("saved") is True and d0["type"] == "mp4" and Path(d0["path"]).parent == OUT
      and Path(d0["path"]).name.startswith("Clip một-") and Path(d0["path"]).read_bytes()[4:8] == b"ftyp"
      and d0["bytes"] == 5012, kq[0])
check("the clip comes from the fresh signed URL, not the listing's thumbnail",
      [f["path"] for f in FILES if f["path"] == "/file/video"] and "note" not in d0, FILES)
check("a download carries NO cookie", FILES and all(f["cookie"] == "" for f in FILES), FILES)
d1 = kq[1]["data"] or {}
check("a file name cannot leave the folder or pick its own extension",
      d1.get("saved") is True and Path(d1["path"]).parent == OUT and Path(d1["path"]).name == "passwd.mp4", kq[1])
d2 = kq[2]["data"] or {}
check("image download: saved as png", d2.get("type") == "png" and Path(d2.get("path", "/x")).read_bytes()[1:4] == b"PNG", kq[2])
check("an unfinished item is not downloaded", kq[3]["error"] and "not finished" in kq[3]["text"], kq[3])
check("a body that is not media is refused and nothing is left behind",
      kq[4]["error"] and "not a video or an image" in kq[4]["text"]
      and not [p for p in OUT.iterdir() if p.suffix in (".part", ".html")], (kq[4], sorted(p.name for p in OUT.iterdir())))
check("save_dir must be absolute", kq[5]["error"] and "absolute" in kq[5]["text"], kq[5])
check("no result shows a signed URL", not any(SIG in k["text"] or "Signature" in k["text"] for k in kq), [k["text"][:200] for k in kq])

# ---- wait ----------------------------------------------------------------------------------------------------------
STATE["w2_polls"] = 0
_, kq, err, _ = session(COOKIE_JSON, [("flow_media_wait", {"project_id": P1, "id": M2, "timeout_s": 20})])
check("wait polls until the clip is done", not kq[0]["error"] and kq[0]["data"]["finished"] is True
      and kq[0]["data"]["status"] == "done" and STATE["w2_polls"] == 2, (kq[0], STATE["w2_polls"]))

# ---- 7. failures ---------------------------------------------------------------------------------------------------
SEEN.clear()
_, kq, err, out = session("SID=wrong-sid-0000000000; HSID=x", [("flow_status", {}), ("flow_projects_list", {})])
check("signed out: says so, tells the owner what to do, sends no call",
      all(k["error"] and "export the cookies again" in k["text"] for k in kq) and not SEEN, kq)
_, kq, err, out = session("SID=redirected-sid-000000", [("flow_status", {})])
check("a redirect to the sign-in page is signed out, and is not followed", kq[0]["error"] and "export the cookies again" in kq[0]["text"], kq[0])
_, kq, err, out = session(None, [("flow_status", {})])
check("no cookies: a clear error", kq[0]["error"] and "No cookies are saved" in kq[0]["text"], kq[0])
_, kq, err, out = session(json.dumps([{"domain": ".google.com", "name": "NID", "value": "abcdefgh12345", "path": "/"}]),
                          [("flow_status", {})])
check("cookies without a Google sign-in: a clear error, nothing sent", kq[0]["error"] and "no Google sign-in" in kq[0]["text"], kq[0])
_, kq, err, out = session("{not json", [("flow_status", {})])
check("broken JSON: a clear error", kq[0]["error"] and "not valid JSON" in kq[0]["text"], kq[0])

SEEN.clear()
_, kq, err, out = session("SID=throttled-sid-000000", [("flow_status", {}), ("flow_projects_list", {}), ("flow_models", {})])
check("throttled: the wait Flow asked for is reported, and the following calls send nothing",
      all(k["error"] and "throttling" in k["text"] for k in kq) and "120 seconds" in kq[0]["text"] and len(SEEN) == 1, (kq, SEEN))

# cookies.txt and header string
SEEN.clear()
netscape = "# Netscape HTTP Cookie File\n" + "\n".join([
    f".google.com\tTRUE\t/\tTRUE\t1899999999\tSID\t{SID}",
    "#HttpOnly_.google.com\tTRUE\t/\tTRUE\t1899999999\tHSID\thttp-only-one",
    ".youtube.com\tTRUE\t/\tTRUE\t1899999999\tYT\tmust-not-leave",
])
_, kq, err, out = session(netscape, [("flow_status", {})])
c1 = (calls_of("nzlxg") or [{}])[0].get("cookie", "")
check("cookies.txt: accepted, HttpOnly rows included, other sites dropped",
      not kq[0]["error"] and "HSID=http-only-one" in c1 and "must-not-leave" not in c1, (kq[0], c1))
SEEN.clear()
_, kq, err, out = session(f"Cookie: SID={SID}; HSID=h1", [("flow_status", {})],
                          {"GOOGLE_FLOW_USER_AGENT": "Mozilla/5.0 TestBrowser"})
check("header string: accepted", not kq[0]["error"] and (calls_of("nzlxg") or [{}])[0].get("cookie") == f"SID={SID}; HSID=h1", kq[0])

check("no secret (cookie, page token, signature) in anything the server printed",
      not any(x in "".join(PRINTED) for x in (SID, AT, SIG)), [x for x in (SID, AT, SIG) if x in "".join(PRINTED)])
check("the server logs one version line and nothing else", err.strip().splitlines()[-1:] == [f"javis-google-flow {m['phien_ban']}"], err[-300:])

shutil.rmtree(OUT, ignore_errors=True)
print()
if _fails:
    print(f"{len(_fails)} FAILED: " + "; ".join(_fails))
    sys.exit(1)
print("all passed")
