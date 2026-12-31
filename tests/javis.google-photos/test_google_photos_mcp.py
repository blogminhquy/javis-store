"""javis-google-photos (written by the store, mcp-nguon/javis-google-photos) against a FAKE Google on 127.0.0.1.

    python tests/javis.google-photos/test_google_photos_mcp.py

Runs the PACKED file (mcp/javis-google-photos-<ver>.tgz) through `npx --package`, exactly as the connector does, so a
packaging mistake fails here too. Needs node/npx, no network: the package has no dependencies.

The fake follows Google's reference for the Photos Picker API (sessions.create / get / delete, mediaItems.list) and the
token endpoint. All ids, names and tokens are made up.

Pinned:
  1. tools/list: four tools, their annotations, and the same tools in the connector's tool_meta.
  2. The whole flow: link, wait, list over two pages, save, session closed at Google.
  3. What is asked of Google per file: original JPEG, JPEG version of a HEIC, smaller size, original, video.
  4. Files: cleaned names, no overwrite, refused when the bytes are not a photo or video, nothing half-written left.
  5. A slow save answers in time, goes on, and the next call finishes without downloading anything twice.
  6. A restarted server still finds the open session; its state file holds no secret and no photo name.
  7. Errors keep Google's own sentence (Javis translates it), and no secret is ever printed.
  8. The connector asks for one Photos permission only and hands over no wider token.
"""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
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
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"  [{str(detail)[:600]}]"))
    if not cond:
        _fails.append(name)


SCOPE = "https://www.googleapis.com/auth/photospicker.mediaitems.readonly"
SECRET, REFRESH = "client-secret-SECRET-123", "refresh-SECRET-456"
MAIL = "owner@example.com"
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 3000
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 900
HEIC = b"\x00\x00\x00\x18ftypheic" + b"\x00" * 2000
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 5000
BASE = ""

LOG = []          # (method, path, query, bearer, body) of every request since fresh()
ALL = []          # the same, never cleared
PRINTED = []      # everything every run wrote to stdout and stderr
S = {}            # the fake's switches, reset by fresh()
LOCK = threading.Lock()


def fresh(**kw):
    LOG.clear()
    S.clear()
    S.update(sessions={}, polls=0, ready_after=2, tokens=0, reject_once=False, api_off=False, scope=SCOPE + " openid",
             no_photos=False, full=False, grant_dead=False, slow=0.0, next=1, items=ITEMS(), gone_as=404)
    S.update(kw)


def item(i, name, mime, w=4032, h=3024, path=None, video=None):
    meta = {"width": w, "height": h}
    if video:
        meta["videoMetadata"] = {"fps": 30, "processingStatus": video}
    return {"id": f"ITEM-{i}", "createTime": "2026-12-20T03:04:05Z", "type": "VIDEO" if video else "PHOTO",
            "mediaFile": {"baseUrl": f"{BASE}/media/{path or i}", "mimeType": mime, "filename": name, "mediaFileMetadata": meta}}


def ITEMS():
    return [item(1, "Đà Lạt (1).jpg", "image/jpeg"), item(2, "IMG_0002.HEIC", "image/heic", 3024, 4032),
            item(3, "..\\..//evil:name?.png", "image/png", 800, 600), item(4, "clip.mov", "video/quicktime", 1920, 1080, video="READY"),
            item(5, "Đà Lạt (1).jpg", "image/jpeg")]


def err(status, code, msg, reason=None):
    e = {"error": {"code": code, "message": msg, "status": status}}
    if reason:
        e["error"]["details"] = [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": reason}]
    return code, e


class Fake(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json", extra=None):
        b = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(b)
        except OSError:
            pass

    def _any(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode() if n else ""
        bearer = (self.headers.get("Authorization") or "").replace("Bearer ", "")
        with LOCK:
            LOG.append((self.command, u.path, q, bearer, body))
            ALL.append(LOG[-1])
        if u.path == "/token":
            f = {k: v[0] for k, v in parse_qs(body).items()}
            if S["grant_dead"] or f.get("refresh_token") != REFRESH or f.get("client_secret") != SECRET:
                return self._send(400, {"error": "invalid_grant", "error_description": "Token has been expired or revoked."})
            S["tokens"] += 1
            idt = "x." + base64.urlsafe_b64encode(json.dumps({"email": MAIL}).encode()).decode().rstrip("=") + ".y"
            return self._send(200, {"access_token": f"ya29.ACCESS-{S['tokens']}", "expires_in": 3599, "scope": S["scope"],
                                    "token_type": "Bearer", "id_token": idt})
        if not bearer.startswith("ya29.ACCESS-") or (S["reject_once"] and bearer == "ya29.ACCESS-1"):
            return self._send(*err("UNAUTHENTICATED", 401, "Request had invalid authentication credentials."))
        if u.path.startswith("/media/"):
            return self.media(u.path[7:])
        if S["api_off"]:
            return self._send(*err("PERMISSION_DENIED", 403, "Google Photos Picker API has not been used in project 123 before "
                                   "or it is disabled. Enable it by visiting https://console.developers.google.com/apis/api/"
                                   "photospicker.googleapis.com/overview?project=123 then retry.", "SERVICE_DISABLED"))
        if u.path == "/v1/sessions" and self.command == "POST":
            if S["no_photos"]:
                return self._send(*err("FAILED_PRECONDITION", 400, "User does not have an active Google Photos account."))
            if S["full"]:
                return self._send(*err("RESOURCE_EXHAUSTED", 429, "Too many sessions."))
            sid = f"sess-{S['next']}"
            S["next"] += 1
            S["sessions"][sid] = 0
            return self._send(200, {"id": sid, "pickerUri": f"{BASE}/picker/{sid}", "expireTime": "2099-01-01T00:00:00Z",
                                    "pollingConfig": {"pollInterval": "1s", "timeoutIn": "1800s"}, "mediaItemsSet": False})
        if u.path.startswith("/v1/sessions/"):
            sid = u.path.rsplit("/", 1)[1]
            if sid not in S["sessions"]:
                if S["gone_as"] == 403:
                    return self._send(*err("PERMISSION_DENIED", 403, "The caller does not have permission"))
                return self._send(*err("NOT_FOUND", 404, "Requested entity was not found."))
            if self.command == "DELETE":
                del S["sessions"][sid]
                return self._send(200, {})
            S["sessions"][sid] += 1
            done = S["sessions"][sid] >= S["ready_after"]
            return self._send(200, {"id": sid, "mediaItemsSet": done, "expireTime": "2099-01-01T00:00:00Z",
                                    **({} if done else {"pollingConfig": {"pollInterval": "1s", "timeoutIn": "1700s"}})})
        if u.path == "/v1/mediaItems":
            sid = q.get("sessionId")
            if sid not in S["sessions"]:
                return self._send(*err("NOT_FOUND", 404, "Requested entity was not found."))
            if S["sessions"][sid] < S["ready_after"]:
                return self._send(*err("FAILED_PRECONDITION", 400, "The user has not finished picking."))
            at = int(q.get("pageToken") or 0)
            page = {"mediaItems": S["items"][at:at + 3]}
            if at + 3 < len(S["items"]):
                page["nextPageToken"] = str(at + 3)
            return self._send(200, page)
        self._send(404, {"error": {"code": 404, "message": "no such path"}})

    do_GET = do_POST = do_DELETE = _any

    def media(self, rest):
        if S["slow"]:
            time.sleep(S["slow"])
        name, _, how = rest.partition("=")
        if name == "elsewhere":
            return self._send(302, b"", extra={"Location": "http://localhost:9/steal"})
        if name == "html":
            return self._send(200, b"<html>not a photo</html>", "text/html")
        if name == "2":
            return self._send(200, HEIC if how == "d" else JPG, "image/heic" if how == "d" else "image/jpeg")
        if name == "3":
            return self._send(200, PNG, "image/png")
        if name == "4":
            return self._send(200, MP4, "video/mp4")
        self._send(200, JPG, "image/jpeg")


srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_port}"

m = next(x for x in mcp_dong_goi.doc_nguon() if x["ten"] == "javis-google-photos")
TGZ = mcp_dong_goi.THU_MUC / mcp_dong_goi.ten_tep(m)
NPX = shutil.which("npx")
if not NPX:
    print("skipped: this machine has no npx")
    sys.exit(0)
TMP = Path(tempfile.mkdtemp(prefix="photos-test-"))
STATE = TMP / "state"


class Server:
    """The packed server, one call at a time, as Javis keeps it open between calls."""

    def __init__(self, extra=None, signed_in=True):
        env = dict(os.environ, GOOGLE_PHOTOS_API_BASE=BASE, GOOGLE_PHOTOS_STATE_DIR=str(STATE))
        for k in ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN"):
            env.pop("GOOGLE_PHOTOS_" + k, None)
        if signed_in:
            env.update(GOOGLE_PHOTOS_CLIENT_ID="id.apps.googleusercontent.com", GOOGLE_PHOTOS_CLIENT_SECRET=SECRET,
                       GOOGLE_PHOTOS_REFRESH_TOKEN=REFRESH)
        env.update(extra or {})
        self.p = subprocess.Popen([NPX, "-y", f"--package={TGZ}", "javis-google-photos"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, encoding="utf-8")
        self.n = 0
        self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})

    def rpc(self, method, params=None):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}}) + "\n")
        self.p.stdin.flush()
        while True:
            line = self.p.stdout.readline()
            if not line:
                raise RuntimeError("server stopped: " + self.p.stderr.read()[-500:])
            PRINTED.append(line)
            o = json.loads(line)
            if o.get("id") == self.n:
                return o

    def call(self, name, **args):
        r = self.rpc("tools/call", {"name": name, "arguments": args}).get("result") or {}
        text = ((r.get("content") or [{}])[0]).get("text") or ""
        if r.get("isError"):
            return {"error": text}
        return json.loads(text)

    def close(self):
        self.p.stdin.close()
        rest, errs = self.p.stdout.read(), self.p.stderr.read()
        PRINTED.extend([rest, errs])
        self.p.wait(timeout=60)
        return errs


def reqs(method, prefix):
    return [x for x in LOG if x[0] == method and x[1].startswith(prefix)]


def media_asked():
    return sorted(x[1][7:] for x in LOG if x[1].startswith("/media/"))


# ---- 1. tools ------------------------------------------------------------------------------------------------------
fresh()
sv = Server()
tools = {t["name"]: t for t in sv.rpc("tools/list")["result"]["tools"]}
READ, WRITE = {"photos_status", "photos_pick_start", "photos_pick_wait"}, {"photos_pick_save"}
check("four tools with the expected names", set(tools) == READ | WRITE, sorted(tools))
check("read tools carry readOnlyHint, save does not", all(tools[n]["annotations"]["readOnlyHint"] is True for n in READ)
      and tools["photos_pick_save"]["annotations"]["readOnlyHint"] is False)
con = json.loads((GOC / "packs/javis.google-photos/connectors/google-photos.json").read_text(encoding="utf-8"))
meta = con["tool_meta"]
check("the connector lists exactly these tools in the same groups", set(meta["read"]) == READ and set(meta["write"]) == WRITE
      and all("*" in x for x in meta["danger"]), meta)
check("the connector runs the packed file this test ran", mcp_dong_goi.tep_tu_args(con["args"]) == TGZ.name, con["args"])
check("its check tool is a read tool", con["validate"]["tool"] in READ)
check("it asks for one Photos permission and no upload or library permission",
      [s for s in con["auth"]["scopes"] if "photo" in s] == [SCOPE] and len(con["auth"]["scopes"]) == 3, con["auth"]["scopes"])
check("the token handed over is not widened by other sign-ins", "include_granted_scopes" not in con["auth"]["authorize_params"]
      and con["auth"]["authorize_params"].get("access_type") == "offline")

# ---- 2. the whole flow ---------------------------------------------------------------------------------------------
st = sv.call("photos_status")
check("status names the account and creates nothing", st.get("signed_in") is True and st["account"] == MAIL
      and not reqs("POST", "/v1/"), st)
a = sv.call("photos_pick_start", max_items=20)
check("start returns Google's link and the account", a.get("link") == f"{BASE}/picker/sess-1" and a["account"] == MAIL
      and a["session_id"] == "sess-1", a)
check("the limit reaches Google", json.loads(reqs("POST", "/v1/sessions")[0][4]) == {"pickingConfig": {"maxItemCount": "20"}})
d1 = TMP / "attachments" / "google-photos"
early = sv.call("photos_pick_save", save_dir=str(d1))
check("saving before Done is a clear error", "not pressed Done" in early.get("error", ""), early)
w = sv.call("photos_pick_wait", session_id="sess-1", timeout_s=20)
check("wait polls until Done, then lists both pages", w.get("finished") is True and w["count"] == 5
      and [x["n"] for x in w["items"]] == [1, 2, 3, 4, 5] and w["items"][3]["kind"] == "video"
      and w["items"][1]["taken_at"] == "2026-12-20T03:04:05Z", w)
check("no file address is shown to the model", "/media/" not in json.dumps(w))
r = sv.call("photos_pick_save", session_id="sess-1", save_dir=str(d1))
names = sorted(p.name for p in d1.iterdir())
check("all five files are saved under cleaned names, a repeated name gets a number",
      r.get("finished") is True and r["saved"] == 5 and names == sorted(
          ["Đà-Lạt-1.jpg", "Đà-Lạt-1-2.jpg", "IMG_0002.jpg", "evil-name.png", "clip.mp4"]), (names, r))
check("no name has a space or a bracket, so a link to it works in the chat", not [n for n in names if set(n) & set(" ()[]")], names)
check("nothing landed outside the folder", sorted(p.name for p in TMP.rglob("*") if p.is_file() and p.parent != d1)
      == ["sessions.json"], [str(p) for p in TMP.rglob("*")])
check("a JPEG and a PNG are asked for as they are, a HEIC as a full-size JPEG, a video as a video",
      media_asked() == ["1=d", "2=w4032-h4032", "3=d", "4=dv", "5=d"], media_asked())
check("the files hold what Google sent", (d1 / "IMG_0002.jpg").read_bytes() == JPG and (d1 / "clip.mp4").read_bytes() == MP4)
check("the session is closed at Google after everything was saved", r.get("session_closed") is True and not S["sessions"], r)
gone = sv.call("photos_pick_wait", session_id="sess-1")
check("a closed session says to start again", "photos_pick_start" in gone.get("error", ""), gone)
none = sv.call("photos_pick_wait")
check("with no open session it says so", "No picking session" in none.get("error", ""), none)

# ---- 3. sizes and choices ------------------------------------------------------------------------------------------
fresh(ready_after=1)
d2 = TMP / "small"
sv.call("photos_pick_start")
check("no limit sends no picking config", json.loads(reqs("POST", "/v1/sessions")[0][4]) == {})
sv.call("photos_pick_wait")
r = sv.call("photos_pick_save", save_dir=str(d2), items=[2, 1, 2], max_px=2048)
check("some items, smaller, and the session stays open", r.get("saved") == 2 and not r.get("session_closed")
      and media_asked() == ["1=w2048-h2048", "2=w2048-h2048"] and S["sessions"], (r, media_asked()))
r = sv.call("photos_pick_save", save_dir=str(TMP / "orig"), items=[2], original=True)
check("original keeps the HEIC file", [f["type"] for f in r.get("files", [])] == ["heic"]
      and (TMP / "orig" / "IMG_0002.heic").read_bytes() == HEIC, r)
for bad, want in (({"save_dir": "attachments"}, "absolute"), ({"save_dir": str(d2), "items": [9]}, "from 1 to 5"),
                  ({"save_dir": str(d2), "original": True, "max_px": 100}, "not both"), ({"save_dir": str(d2), "max_px": 1}, "max_px"),
                  ({"save_dir": str(d2), "session_id": "../x y"}, "session_id")):
    k = sv.call("photos_pick_save", **bad)
    check(f"refused: {want}", want in k.get("error", ""), k)

# ---- 4. bad files --------------------------------------------------------------------------------------------------
fresh(ready_after=1)
S["items"] = [item(1, "ok.jpg", "image/jpeg"), item(6, "page.jpg", "image/jpeg", path="html"),
              item(7, "away.jpg", "image/jpeg", path="elsewhere"), item(8, "cooking.mp4", "video/mp4", video="PROCESSING")]
d3 = TMP / "bad"
d3.mkdir()
(d3 / "ok.jpg").write_bytes(b"mine")
sv.call("photos_pick_start")
sv.call("photos_pick_wait")
r = sv.call("photos_pick_save", save_dir=str(d3))
why = {f["name"]: f["why"] for f in r.get("failed", [])}
check("one file saved, three refused with a reason", r.get("saved") == 1 and set(why) == {"page.jpg", "away.jpg", "cooking.mp4"}
      and "not a photo" in why["page.jpg"] and "does not download from" in why["away.jpg"] and "processing" in why["cooking.mp4"], r)
check("an existing file is never written over", (d3 / "ok.jpg").read_bytes() == b"mine" and (d3 / "ok-2.jpg").read_bytes() == JPG)
check("no half-written file is left", sorted(p.name for p in d3.iterdir()) == ["ok-2.jpg", "ok.jpg"], list(d3.iterdir()))
check("a session with failures stays open for another try", S["sessions"] and not r.get("session_closed"))
before = len(media_asked())
S["items"][1]["mediaFile"]["baseUrl"] = f"{BASE}/media/1"
r = sv.call("photos_pick_save", save_dir=str(d3))
check("another try fetches only what failed", r.get("saved") == 2 and len(media_asked()) - before == 2, (r, media_asked()))
sv.close()

# ---- 5. slow downloads ---------------------------------------------------------------------------------------------
fresh(ready_after=1, slow=0.8)
S["items"] = [item(i, f"p{i}.jpg", "image/jpeg", path="1") for i in range(1, 11)]
sv = Server({"GOOGLE_PHOTOS_SAVE_MS": "500"})
sv.call("photos_pick_start")
sv.call("photos_pick_wait")
d4 = TMP / "slow"
t0, rounds, r = time.time(), 0, {}
while rounds < 20:
    r = sv.call("photos_pick_save", save_dir=str(d4))
    rounds += 1
    if rounds == 1:
        check("a slow save answers in time and says the rest goes on", r.get("finished") is False
              and r["still_downloading"] == 10 and time.time() - t0 < 5, r)
    if r.get("finished"):
        break
check("calling again finishes, and nothing is downloaded twice", r.get("saved") == 10 and rounds > 2
      and len(media_asked()) == 10 and len(list(d4.iterdir())) == 10, (rounds, len(media_asked()), r))
sv.close()

# ---- 6. restart ----------------------------------------------------------------------------------------------------
fresh(ready_after=1)
sv = Server()
sv.call("photos_pick_start")
errs = sv.close()
check("the server logs one version line and nothing else", errs.strip().splitlines()[-1:] == [f"javis-google-photos {m['phien_ban']}"], errs[-300:])
raw = (STATE / "sessions.json").read_text(encoding="utf-8")
check("the state file holds ids and dates only", set(json.loads(raw)[0]) == {"id", "created", "expires", "max"}
      and not any(x in raw for x in (SECRET, REFRESH, "ya29", MAIL, BASE)), raw)
sv = Server()
w = sv.call("photos_pick_wait")
check("a restarted server still finds the open session", w.get("finished") is True and w["session_id"] == "sess-1", w)

# ---- 7. errors -----------------------------------------------------------------------------------------------------
S["reject_once"] = True
S["tokens"] = 0
sv.close()
sv = Server()
w = sv.call("photos_pick_wait", session_id="sess-1")
check("an access token that died early is read again once", w.get("finished") is True and S["tokens"] == 2, (w, S["tokens"]))
fresh(gone_as=403)
k = sv.call("photos_pick_wait", session_id="sess-9")
check("a session of another account reads as ended, not as a missing permission", "photos_pick_start" in k.get("error", ""), k)
check("and status still passes when Google hides unknown sessions behind 403", sv.call("photos_status").get("signed_in") is True)
fresh(api_off=True)
for tool in ("photos_status", "photos_pick_start"):
    k = sv.call(tool)
    check(f"{tool}: API not enabled keeps Google's sentence and link", "has not been used in project" in k.get("error", "")
          and "SERVICE_DISABLED" in k["error"] and "https://console.developers.google.com/apis/" in k["error"], k)
fresh(scope="openid https://www.googleapis.com/auth/userinfo.email")
k = sv.call("photos_status")
check("signed in without the Photos permission is caught", "insufficient authentication scopes" in k.get("error", ""), k)
fresh(no_photos=True)
k = sv.call("photos_pick_start")
check("an account without Google Photos is explained", "photos.google.com" in k.get("error", ""), k)
fresh(full=True)
k = sv.call("photos_pick_start")
check("too many sessions says to wait", "Wait a minute" in k.get("error", ""), k)
fresh()
S["items"] = []
S["ready_after"] = 1
sv.call("photos_pick_start")
k = sv.call("photos_pick_wait")
check("Done with nothing picked is said plainly", k.get("count") == 0 and "without picking" in k["next"], k)
fresh(grant_dead=True)
k = sv.call("photos_status")
check("an expired sign-in keeps invalid_grant and names the 7-day cause", "invalid_grant" in k.get("error", "")
      and "Testing" in k["error"], k)
sv.close()
sv = Server(signed_in=False)
fresh()
k = sv.call("photos_status")
check("not signed in yet: a clear error, no request made", "not signed in" in k.get("error", "") and not LOG, k)
sv.close()
sv = Server({"GOOGLE_PHOTOS_API_BASE": "http://example.com"})
check("a test address that is not loopback is ignored", "example.com" not in json.dumps(sv.rpc("tools/list")))
sv.close()
everything = "".join(PRINTED)
check("no secret or token was ever printed", not any(x in everything for x in (SECRET, REFRESH, "ya29.")))
check("every request went to the token endpoint, the picker or a file, the secret only to the first",
      len(ALL) > 60 and all(x[1] == "/token" or (x[1].startswith(("/v1/", "/media/")) and SECRET not in x[4] and REFRESH not in x[4])
                            for x in ALL), len(ALL))

shutil.rmtree(TMP, ignore_errors=True)
srv.shutdown()
print("\n" + ("ALL OK" if not _fails else f"{len(_fails)} FAILED: " + "; ".join(_fails)))
sys.exit(1 if _fails else 0)
