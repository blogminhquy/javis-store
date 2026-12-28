"""Answers that do not go out, and chats whose mark was forgotten (javis.pancake-chat 1.5.0).

    JAVIS_OS_DIR=../javis-os python tests/javis.pancake-chat/test_pancake_send.py

No network: Pancake is a function behind httpx.MockTransport. Issues #2820 and #2832 of Javis OS:
1. A passing failure is tried again and the customer gets the message once.
2. A lasting failure is reported, with how much of a long answer went out.
3. A timeout after the request left: the chat is read first, and again before every later try. The message is there: not
   sent again. It is not: sent again. The chat cannot be read, or this is a one-off send from the inbox: never sent
   twice, the outcome is "unsure".
4. A refusal that will not change (the token, a bad request) is not repeated.
5. A failed file is reported, an upload is tried again, a file that may have arrived is not.
6. A good look at the page does not clear the last send error; the next answer that goes out does.
7. A page with more chats than marks: a forgotten chat never brings back old messages, not even right after the update,
   and one message with a wrong time in the future does not silence the page.
8. A comment answer with a picture that Pancake breaks on still reaches the customer in words. A line sent from inside
   the look at the page is tried once, so the other chats do not wait.
"""
import asyncio
import contextlib
import importlib.util
import io
import itertools
import json
import os
import re
import sys
import tempfile
import types
import unicodedata
from pathlib import Path

STORE = Path(__file__).resolve().parents[2]
ROOT = Path(os.environ.get("JAVIS_OS_DIR") or (STORE.parent / "javis-os")).resolve()
SERVER = ROOT / "server"
if not (SERVER / "channels" / "__init__.py").is_file():
    raise SystemExit(f"Javis OS checkout not found at {ROOT} (set JAVIS_OS_DIR)")
sys.path.insert(0, str(SERVER))
os.environ["JAVIS_STATE_DIR"] = tempfile.mkdtemp(prefix="javis-pancake-send-")

import httpx  # noqa: E402

# What the core hears of each send. A stand-in, so the test also runs on a Javis OS that has no `bot_delivery` yet.
NOTES = []
stand_in = types.ModuleType("bot_delivery")
stand_in.note = lambda ok, error="", unsure=False, quiet=False: NOTES.append("ok" if ok else "unsure" if unsure else "no")
stand_in.current = lambda: None
real_core_module = sys.modules.get("bot_delivery")
import bot_gateway  # noqa: E402,F401
sys.modules["bot_delivery"] = stand_in


def load(name):
    spec = importlib.util.spec_from_file_location(name, STORE / "packs" / "javis.pancake-chat" / "channels" / "pancake.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


m = load("pancake_under_test")
m.SEND_WAIT_S, m.LOOK_WAITS_S = 0.0, (0.0, 0.0)
PAGE, TOKEN = "spo_1", "tok-SECRET"
CREDS = json.dumps({"page_id": PAGE, "page_access_token": TOKEN})
CLIENT = httpx.AsyncClient
IDS = itertools.count(1)        # one count for the whole test: the pack remembers the ids it sent
fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (("  [" + str(extra)[:400] + "]") if extra and not cond else ""))
    if not cond:
        fails.append(name)


def iso(t):
    import datetime
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000000")


class Pancake:
    """`plan` answers the sends in order: "ok", an HTTP status, "timeout" (nothing arrived), "arrived" (a timeout, but the
    customer has it), "late" (the same, seen in the chat only from the second read on), "offline" (no connection). `reads` does the same for reading a chat, `uploads` for uploads."""

    def __init__(self, *plan, reads=(), uploads=()):
        self.plan, self.reads, self.uploads = list(plan), list(reads), list(uploads)
        self.tries, self.got, self.chats, self.clock = 0, [], {}, 5000.0
        self.late = None
        self.shown = str        # how the page's own words come back when the chat is read

    def add(self, chat, text, frm, at=None):
        self.clock += 1
        t = self.clock if at is None else at
        self.chats.setdefault(chat, []).append({"id": f"m{next(IDS)}", "original_message": text, "inserted_at": iso(t),
                                                "from": frm})
        return self.chats[chat][-1]["id"]

    def _fault(self, step, req):
        if step == "offline":
            raise httpx.ConnectError("no route", request=req)
        if step in ("timeout", "arrived", "late"):
            raise httpx.ReadTimeout("slow", request=req)
        if isinstance(step, int):
            return httpx.Response(step, json={"success": False, "message": f"trouble {step}"})
        return None

    def __call__(self, req):
        path = req.url.path
        if path.endswith("/upload_contents"):
            return self._fault(self.uploads.pop(0) if self.uploads else "ok", req) or httpx.Response(
                200, json={"success": True, "id": "content-1"})
        chat = re.search(r"/conversations/([^/]+)/messages", path)
        if chat and req.method == "GET":
            bad = self._fault(self.reads.pop(0) if self.reads else "ok", req)
            if self.late and self.late[0] == 0:
                self.add(*self.late[1:])
                self.late = None
            elif self.late:
                self.late[0] -= 1
            return bad or httpx.Response(200, json={"success": True, "messages": self.chats.get(chat.group(1), [])[::-1][:30],
                                                    "conv_from": {"id": "cus", "name": "Lan"}})
        if chat:
            self.tries += 1
            step = self.plan.pop(0) if self.plan else "ok"
            body = json.loads(req.content)
            mid = ""
            if step in ("ok", "arrived"):
                self.got.append(body.get("message") or body.get("content_ids"))
                mid = self.add(chat.group(1), self.shown(body.get("message") or ""), {"id": PAGE, "admin_name": "Public API"})
            if step == "late":
                self.got.append(body.get("message"))
                self.late = [1, chat.group(1), body.get("message"), {"id": PAGE, "admin_name": "Public API"}]
            return self._fault(step, req) or httpx.Response(200, json={"success": True, "id": mid})
        convs = [{"id": c, "type": "INBOX", "updated_at": ms[-1]["inserted_at"], "from": {"id": "cus", "name": "Lan"}}
                 for c, ms in self.chats.items()]
        return httpx.Response(200, json={"success": True, "conversations": sorted(
            convs, key=lambda c: c["updated_at"], reverse=True)[:60]})

    @contextlib.contextmanager
    def on(self):
        httpx.AsyncClient = lambda **kw: CLIENT(transport=httpx.MockTransport(self), **kw)
        try:
            yield
        finally:
            httpx.AsyncClient = CLIENT


def bot(answer="", files=(), mod=m):
    async def answer_fn(text, meta, progress):
        return {"text": answer, "files": [{"path": str(f), "caption": ""} for f in files]}
    b = mod.PancakeBot(CREDS, "", answer_fn, giau_trang_thai=True, account_id="acc")
    b._state = {"baseline": 0.0, "baseline_msg": 0.0, "marks": {}, "seen": [], "seen_set": set(), "comments_on": False}
    return b


def turn(p, answer, files=(), mod=m, chat="c1"):
    """The customer wrote, the poller read it, the bot answers: (what the core heard, the bot, the log)."""
    NOTES.clear()
    p.add("c1", "Còn hàng không?", {"id": "cus", "name": "Lan"})
    b = bot(answer, files, mod)
    b._state["marks"]["c1"] = [p.clock, p.clock]
    log = io.StringIO()

    async def go():
        async with httpx.AsyncClient() as client:
            await b._handle_turn(client, chat, "Còn hàng không?", {})
    with p.on(), contextlib.redirect_stderr(log):
        asyncio.run(go())
    return list(NOTES), b, log.getvalue()


LONG = ("Dạ còn ạ. " * 170).strip() + "\n" + ("Size M ạ. " * 170).strip()       # two messages

# ---- 1, 2 ----
p = Pancake(429)
notes, b, _ = turn(p, "Dạ còn ạ")
check("1. refused once (429), then taken: the customer has it once", p.got == ["Dạ còn ạ"] and notes == ["ok"], (p.got, notes))
p = Pancake("offline", "offline")
notes, b, _ = turn(p, "Dạ còn ạ")
check("1. no connection twice, then taken: once", p.got == ["Dạ còn ạ"] and notes == ["ok"] and not b._send_error, notes)
p = Pancake(429, 429, 429, 429)
notes, b, log = turn(p, "Dạ còn ạ")
check("2. refused every time: reported after three tries", notes == ["no"] and p.tries == 3 and "trouble 429" in b.last_error, (notes, p.tries))
check("2. the log says so, without the token", "c1" in log and "trouble 429" in log and TOKEN not in log, log)
p = Pancake("ok", 400)
notes, b, _ = turn(p, LONG)
check("2. the second message fails: one out, one not, and the bot card says 1/2", notes == ["ok", "no"] and "1/2" in b.last_error
      or notes == ["ok", "no"] and "1 of 2" in b.last_error, (notes, b.last_error))

# ---- 3 ----
p = Pancake("arrived")
notes, b, _ = turn(p, "Dạ còn ạ")
check("3. a timeout, but the message is in the chat: not sent again", p.got == ["Dạ còn ạ"] and p.tries == 1 and notes == ["ok"], (p.got, notes))
p = Pancake("timeout")
notes, b, _ = turn(p, "Dạ còn ạ")
check("3. a timeout and the message is not there: sent again, once", p.got == ["Dạ còn ạ"] and p.tries == 2 and notes == ["ok"], (p.got, notes))
p = Pancake("arrived", reads=["timeout"])
notes, b, _ = turn(p, "Dạ còn ạ")
check("3. the chat cannot be read: never sent twice, unsure", p.tries == 1 and notes == ["unsure"], (p.tries, notes))
p = Pancake("timeout")
p.add("c1", "Dạ còn ạ", {"id": PAGE, "admin_name": "Mai"})
notes, b, _ = turn(p, "Dạ còn ạ")
check("3. the same words from before the customer's message are not taken for this one", p.got == ["Dạ còn ạ"] and p.tries == 2, p.tries)
p = Pancake("timeout", "timeout", "timeout")
notes, b, _ = turn(p, "Dạ còn ạ")
check("3. three timeouts, never seen in the chat: no fourth try, and nobody claims to know", notes == ["unsure"] and p.tries == 3, (notes, p.tries))
p = Pancake("late")
notes, b, _ = turn(p, "Dạ còn ạ")
check("3. the message shows in the chat a moment late: the second look finds it", p.got == ["Dạ còn ạ"] and p.tries == 1 and notes == ["ok"], (p.got, notes))
p = Pancake("timeout", 429, 429)
notes, b, _ = turn(p, "Dạ còn ạ")
check("3. a timeout, then plain refusals: still not certain", notes == ["unsure"] and p.tries == 3, (notes, p.tries))
p = Pancake("late", 429, "ok")
m.LOOK_WAITS_S = (0.0,)          # one look per round, so the first round misses the message
notes, b, _ = turn(p, "Dạ còn ạ")
m.LOOK_WAITS_S = (0.0, 0.0)
check("3. seen only after a later refusal: that look counts too, the customer has it once",
      p.got == ["Dạ còn ạ"] and p.tries == 2 and notes == ["ok"], (p.got, p.tries, notes))
p = Pancake("arrived")
p.shown = lambda t: unicodedata.normalize("NFD", t).replace("&", "&amp;")
notes, b, _ = turn(p, "Áo & quần còn ạ")
check("3. Pancake shows the same words written another way: still the same message", p.tries == 1 and notes == ["ok"], (p.got, notes))
p = Pancake("arrived")
notes, b, _ = turn(p, "Dạ còn ạ")
check("3. the poller does not take the message that arrived for a staff reply",
      b._who(p.chats["c1"][-1], "cus", "c1") == "javis")
p = Pancake("timeout")
with p.on():
    ok, err = asyncio.run(m.gui({"id": "acc", "token": CREDS}, "c1", "Dạ"))
check("3. from the inbox an unclear send is not repeated and says to check first", not ok and p.tries == 1
      and ("Chưa rõ" in err or "Unclear" in err), (ok, err, p.tries))

# ---- 4 ----
for status in (400, 401):
    p = Pancake(status)
    notes, b, _ = turn(p, "Dạ còn ạ")
    check(f"4. HTTP {status} is not repeated", p.tries == 1 and notes == ["no"], (p.tries, notes))

# ---- 5 ----
photo = Path(tempfile.mkdtemp()) / "menu.jpg"
photo.write_bytes(b"\xff\xd8\xff" + b"0" * 64)
p = Pancake("ok", 400)
notes, b, log = turn(p, "Menu đây ạ", [photo])
check("5. a refused photo is reported and logged on a customer bot", notes == ["ok", "no"] and "trouble 400" in log, (notes, log))
p = Pancake("ok", "ok", uploads=["timeout", 503])
notes, b, _ = turn(p, "Menu đây ạ", [photo])
check("5. an upload that breaks off is tried again", notes == ["ok", "ok"] and p.got[-1] == ["content-1"], (notes, p.got))
p = Pancake("ok", "arrived")
notes, b, _ = turn(p, "Menu đây ạ", [photo])
check("5. a photo that may have arrived is not sent twice", notes == ["ok", "unsure"] and p.tries == 2, (notes, p.tries))

# ---- 6 ----
p = Pancake(400)
notes, b, _ = turn(p, "Dạ còn ạ")


async def looks(b, p, times=2):
    m.POLL_MIN = 0
    b._interval = lambda: 0
    b._state["baseline"] = b._state["baseline_msg"] = p.clock
    b.start()
    for _ in range(100):
        await asyncio.sleep(0.01)
        if b.status == "polling":
            break
    said = (b.status, b.last_error)
    b.stop()
    return said

with p.on():
    status, said = asyncio.run(looks(b, p))
check("6. reading the page works again, the send error still shows", status == "polling" and "trouble 400" in said, (status, said))
b._note("c1", 1)
check("6. the next answer that goes out clears it", b._send_error == "")

# An older Javis OS: no inbox marks, everything else the same.
del sys.modules["bot_delivery"]
finder = types.SimpleNamespace(find_spec=lambda name, *a: (_ for _ in ()).throw(ImportError(name)) if name == "bot_delivery" else None)
sys.meta_path.insert(0, finder)
old = load("pancake_on_an_older_core")
sys.meta_path.remove(finder)
old.SEND_WAIT_S, old.LOOK_WAITS_S = 0.0, (0.0, 0.0)
p = Pancake(400)
notes, b, _ = turn(p, "Dạ còn ạ", mod=old)
check("an older Javis OS: the pack still loads, answers and keeps the error on the bot card",
      old.PancakeBot.REPORTS_DELIVERY is False and m.PancakeBot.REPORTS_DELIVERY is True and "trouble 400" in b.last_error, b.last_error)

# ---- 7 ----
m.MAX_MARKS = 5
CUS, STAFF = {"id": "cus", "name": "Lan"}, {"id": PAGE, "admin_name": "Mai", "admin_id": "u1"}


async def forgotten(p, state=None):
    """An old customer chat (c0), then more chats than marks; a staff member then writes in c0. What the bot answers."""
    asked = []

    async def answer_fn(text, meta, progress):
        asked.append(text)
        return {"text": "", "files": [], "im_lang": True}

    async def event_fn(kind, payload):
        pass
    b = m.PancakeBot(CREDS, "", answer_fn, event_fn=event_fn, giau_trang_thai=True, account_id="acc")
    b._state = b._load_state()
    async with httpx.AsyncClient() as client:
        if state is None:
            p.add("start", "hi", CUS)
            await b.poll_once(client)
            for i in range(9):
                p.add(f"c{i}", f"câu hỏi {i}", CUS)
                await b.poll_once(client)
        b._state["seen"], b._state["seen_set"] = [], set()       # long enough ago that the ids are forgotten too
        await asyncio.gather(*b._current.values(), return_exceptions=True)
        asked.clear()
        p.add("c0", "Mai trả lời chị nhé", STAFF)
        await b.poll_once(client)
        await asyncio.gather(*b._current.values(), return_exceptions=True)
        quiet = list(asked)
        p.add("c1", "Còn hàng không?", CUS)
        await b.poll_once(client)
        await asyncio.gather(*b._current.values(), return_exceptions=True)
    return quiet, asked, b

p = Pancake()
with p.on():
    quiet, asked, b = asyncio.run(forgotten(p))
check("7. a staff message in a forgotten chat does not bring its old messages back", quiet == [], quiet)
check("7. a new message in a forgotten chat is still answered, alone", asked == ["Còn hàng không?"], asked)
check("7. the marks stay capped", len(b._state["marks"]) == 5, len(b._state["marks"]))

# State saved by 1.4.0: marks already cut, baselines still at the day the page was connected.
f = b._state_file()
saved = json.loads(f.read_text(encoding="utf-8"))
saved.update(baseline=1.0, baseline_msg=1.0, seen=[])
f.write_text(json.dumps(saved), encoding="utf-8")
with p.on():
    p.chats.pop("c1")
    p.add("c1", "câu hỏi cũ", CUS, at=5003.0)
    quiet, asked, b = asyncio.run(forgotten(p, state=saved))
check("7. right after the update too: the baselines move on load", quiet == [] and asked == ["Còn hàng không?"], (quiet, asked))

# Chats that wait for the next look (more news than one look reads) are not forgotten with the marks.
m.MAX_CHATS_PER_POLL = 3
p = Pancake()
f.unlink()


async def burst():
    asked = []

    async def answer_fn(text, meta, progress):
        asked.append(text)
        return {"text": "", "files": [], "im_lang": True}
    b = m.PancakeBot(CREDS, "", answer_fn, giau_trang_thai=True, account_id="acc")
    async with httpx.AsyncClient() as client:
        p.add("start", "hi", CUS)
        await b.poll_once(client)
        for i in range(20):
            p.add(f"b{i}", f"tin {i}", CUS)
        for _ in range(8):
            await b.poll_once(client)
        await asyncio.gather(*b._current.values(), return_exceptions=True)
    return asked

with p.on():
    asked = asyncio.run(burst())
check("7. a burst of 20 chats with 5 marks: every one is read, once", sorted(asked) == sorted(f"tin {i}" for i in range(20)), asked)

# One chat holds a message dated hours ahead; when its mark is cut, the page's floor must stay where the other chats are.
m.MAX_CHATS_PER_POLL = 15
p = Pancake()
f.unlink()


async def wrong_clock():
    asked = []

    async def answer_fn(text, meta, progress):
        asked.append(text)
        return {"text": "", "files": [], "im_lang": True}
    b = m.PancakeBot(CREDS, "", answer_fn, giau_trang_thai=True, account_id="acc")
    async with httpx.AsyncClient() as client:
        p.add("start", "hi", CUS)
        await b.poll_once(client)
        p.add("odd", "giờ sai", CUS, at=p.clock + 7 * 3600)
        p.add("odd", "tin sau", CUS)
        await b.poll_once(client)
        for i in range(12):
            p.add(f"w{i}", f"tin {i}", CUS)
            await b.poll_once(client)
        await asyncio.gather(*b._current.values(), return_exceptions=True)
    return asked, b

with p.on():
    asked, b = asyncio.run(wrong_clock())
check("7. a message with a wrong time in the future does not silence the page",
      "odd" not in b._state["marks"] and [a for a in asked if a.startswith("tin ") and a != "tin sau"] == [f"tin {i}" for i in range(12)],
      (asked, b._state["marks"], b._state["baseline_msg"]))

# ---- 8 ----
for step, want, heard in ((500, ["Dạ 200k ạ"], ["no", "ok"]), ("arrived", ["Dạ 200k ạ"], ["ok"])):
    p = Pancake(step)
    p.add("77", "Giá sao shop?", {"id": "cus", "name": "Lan"})
    notes, b, _ = turn(p, "Dạ 200k ạ", [photo], chat="cmt:77")
    check(f"8. a comment answer with a picture, {step}: the customer has the words once", p.got == want and notes == heard, (p.got, notes))
p = Pancake("timeout", reads=["ok", "timeout"])
p.add("77", "Giá sao shop?", {"id": "cus", "name": "Lan"})
notes, b, _ = turn(p, "Dạ 200k ạ", [photo], chat="cmt:77")
check("8. the thread cannot be read: nothing goes out twice", p.tries == 1 and notes == ["unsure"], (p.got, notes, p.tries))
p = Pancake(429, 429)
b = bot()


async def one_line():
    async with httpx.AsyncClient() as client:
        return await b._send(client, "c1", "Đã xoá trí nhớ")
with p.on(), contextlib.redirect_stderr(io.StringIO()):
    went = asyncio.run(one_line())
check("8. a line sent from inside the look at the page is tried once", went is False and p.tries == 1, p.tries)

print()
if fails:
    print(f"{len(fails)} failed")
    sys.exit(1)
print("all ok")
