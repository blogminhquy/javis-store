// `javis-wechat mcp`: an MCP server (stdio, JSON-RPC one object per line) over the session `login` saved.
// It keeps the WeChat Web session alive by polling it the way the browser client does, picks up after network
// drops, and stops for good when WeChat ends the session (signed out on the phone, signed in on another computer,
// expired). The same account can then sign in again with `wechat_relogin`, in this same folder.
import fs from "node:fs";
import path from "node:path";
import { LIMITS, SendBudget } from "./limits.mjs";
import { dirs, readJson, takeLock, writeJson } from "./paths.mjs";
import { signIn } from "./signin.mjs";
import { isGroupId, isPersonId, Store } from "./store.mjs";
import { plain } from "./text.mjs";
import { LoggedOut, MAX_MEDIA, qrImageUrl, VERSION, WebClient } from "./web.mjs";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const BACKOFF = [2000, 5000, 15000, 30000, 60000];
const STOPPED = ["logged_out", "busy", "not_signed_in"];
const KEEP_MEDIA = 300;
const RELOGIN_MS = 4 * 60 * 1000;

const warn = (text) => {
  try {
    process.stderr.write(`javis-wechat: ${text}\n`);
  } catch {
    // stderr closed
  }
};

export class Session {
  // `clientOptions` is for the tests (a local stand-in for WeChat's hosts).
  constructor(clientOptions = {}) {
    this.d = dirs();
    this.clientOptions = clientOptions;
    this.store = new Store(this.d.store);
    this.budget = new SendBudget(this.d.store);
    this.client = null;
    this.state = "starting";
    this.error = "";
    this.attempt = 0;
    this.loopId = 0;
    this.waiters = [];
    this.relogin = null;
    this.saveTimer = null;
    this.closed = false;
    // resolves once the session knows where it stands (connecting, not signed in, busy...), so a status call made
    // right after start does not just answer "starting"
    this.settled = new Promise((r) => {
      this.settle = r;
    });
  }

  start() {
    const lock = takeLock(this.d.lock);
    if (!lock.ok) {
      // Usually the previous copy of this server, still shutting down after a Javis restart: try again shortly
      // instead of polling the same session twice (each copy would get half of the messages).
      this.stop("busy", lock.pid
        ? `this WeChat session is open in another process (pid ${lock.pid}); only one may hold it. Retrying every 10 seconds.`
        : `could not lock the session: ${lock.error}`);
      if (lock.pid) setTimeout(() => this.start(), 10000).unref();
      return;
    }
    const saved = readJson(this.d.session, null);
    if (!saved || !saved.sid || !saved.host) {
      this.stop("not_signed_in", "not signed in. In Javis: Connections, WeChat personal, Connect, and scan the QR code.");
      return;
    }
    this.client = new WebClient({ ...this.clientOptions, session: saved });
    this.state = "connecting";
    this.open().catch((e) => this.failed(e));
  }

  // Start the saved session (again): who I am, the address book, then the long poll.
  async open() {
    const c = this.client;
    const init = await c.init();
    this.store.beginSession(c.me);
    this.store.upsertContacts(init.ContactList);
    this.save();
    c.statusNotify(3).catch(() => {});
    try {
      this.store.upsertContacts(await c.getContacts());
    } catch (e) {
      if (e instanceof LoggedOut) throw e;
      warn(`address book not loaded (${e.message}); contacts are looked up one by one`);
    }
    this.store.assignAll();
    if (this.closed) return;
    this.state = "open";
    this.error = "";
    this.attempt = 0;
    this.settle();
    this.waiters.splice(0).forEach((w) => w());
    this.loopId += 1;
    this.loop(this.loopId);
  }

  async loop(id) {
    let errors = 0;
    let idle = 0;
    while (this.loopId === id && this.state === "open" && !this.closed) {
      const t0 = Date.now();
      try {
        const selector = await this.client.syncCheck();
        let busy = false;
        if (selector !== 0) busy = await this.onSync(await this.client.sync());
        errors = 0;
        this.saveSoon();
        // WeChat now and then answers the long poll at once with nothing to say, over and over: never spin on it.
        if (!busy && Date.now() - t0 < 1000) {
          idle += 1;
          await sleep(Math.min(5000, 500 * idle));
        } else idle = 0;
      } catch (e) {
        if (this.loopId !== id || this.closed) return;
        if (e instanceof LoggedOut) return this.ended(e);
        errors += 1;
        if (errors >= 3) return this.failed(e);
        await sleep(2000 * errors);
      }
    }
  }

  // Returns true when the sync carried something.
  async onSync(d) {
    this.store.upsertContacts(d.ModContactList);
    const me = this.client.me;
    for (const m of d.AddMsgList || []) {
      if (Number(m.MsgType) === 51) continue;   // "the phone opened a chat", not a message
      const peer = m.FromUserName === me ? m.ToUserName : m.FromUserName;
      const known = this.store.users.get(peer);
      if (peer && peer.startsWith("@") && (!known || (peer.startsWith("@@") && !known.members))) {
        try {
          this.store.upsertContacts(await this.client.batchGetContact([peer]));
        } catch (e) {
          if (e instanceof LoggedOut) throw e;
        }
      }
      const got = this.store.add(m);
      if (got && got.media) this.fetchMedia(got);
    }
    return !!((d.AddMsgList && d.AddMsgList.length) || (d.ModContactList && d.ModContactList.length));
  }

  // What a customer sends in a private chat (image, voice note, file, video) is downloaded so the inbox bot can use
  // it. Until the download ends, `media_pending` holds the event back from `wechat_get_updates`.
  fetchMedia({ chat, rec, media }) {
    rec.media_pending = Date.now();
    this.client.getMedia(media)
      .then((got) => {
        if (!got) return;
        fs.mkdirSync(this.d.media, { recursive: true, mode: 0o700 });
        const file = path.join(this.d.media, mediaName(rec.id, media, got.type));
        fs.writeFileSync(file, got.data, { mode: 0o600 });
        rec.media = file;
        prune(this.d.media);
      })
      .catch((e) => warn(`media download failed: ${e.message}`))
      .finally(() => {
        delete rec.media_pending;
        this.store.markDirty(chat);
      });
  }

  // Not a sign-out: the network, or WeChat hiccuping. Try the saved session again, slower each time.
  failed(e) {
    if (this.closed || STOPPED.includes(this.state)) return;
    if (e instanceof LoggedOut) return this.ended(e);
    this.loopId += 1;
    this.state = "reconnecting";
    this.error = e && e.message ? e.message : String(e);
    this.settle();
    const wait = BACKOFF[Math.min(this.attempt, BACKOFF.length - 1)];
    this.attempt += 1;
    setTimeout(() => {
      if (this.closed || this.state !== "reconnecting") return;
      this.open().catch((err) => this.failed(err));
    }, wait).unref();
  }

  ended(e) {
    this.loopId += 1;
    this.stop("logged_out", `WeChat ended this web session (code ${e.code}): it was signed out on the phone, opened on `
      + "another computer, or it expired. To sign the same account in again, call wechat_relogin and show its QR to "
      + "the owner. Or delete the connection in Javis and scan again.");
  }

  stop(state, error) {
    this.state = state;
    this.error = error;
    this.settle();
    this.waiters.splice(0).forEach((w) => w());
  }

  async ready(ms = 25000) {
    if (this.state === "open") return this.client;
    if (!["starting", "connecting", "reconnecting"].includes(this.state)) throw new Error(this.error || this.state);
    await Promise.race([new Promise((r) => this.waiters.push(r)), sleep(ms)]);
    if (this.state === "open") return this.client;
    throw new Error(this.error || "WeChat is not connected yet, try again in a moment");
  }

  save() {
    if (!this.client) return;
    try {
      this.client.s.saved_at = Date.now();
      writeJson(this.d.session, this.client.s);
    } catch (e) {
      warn(`session not saved: ${e.message}`);
    }
  }

  saveSoon() {
    if (this.saveTimer) return;
    this.saveTimer = setTimeout(() => {
      this.saveTimer = null;
      this.save();
    }, 10000);
    this.saveTimer.unref();
  }

  // The same account signs in again, into this same folder, so the connection (and the inbox bound to it) stays.
  // Returns at once with the QR to show; the scan is awaited in the background.
  startRelogin() {
    if (this.state === "open") return { state: "open", note: "already signed in, nothing to do" };
    if (!["logged_out", "not_signed_in"].includes(this.state)) {
      throw new Error(`a new sign-in is only for a session WeChat ended; this one is "${this.state}"${this.error ? ": " + this.error : ""}`);
    }
    if (this.relogin && this.relogin.until > Date.now() && !this.relogin.done) return reloginView(this.relogin);
    const saved = readJson(this.d.session, null);
    const expectUin = saved && saved.uin ? String(saved.uin) : "";
    const client = new WebClient(this.clientOptions);
    const job = { uuid: "", until: Date.now() + RELOGIN_MS, done: false, scanned: false, error: "" };
    this.relogin = job;
    const first = new Promise((resolve, reject) => {
      signIn(client, {
        onQr: (uuid) => {
          job.uuid = uuid;
          resolve();
        },
        onScanned: () => {
          job.scanned = true;
        },
        giveUpAt: job.until,
        wanted: () => this.relogin === job && !this.closed,
      }).then(async () => {
        if (expectUin && String(client.s.uin) !== expectUin) {
          throw new Error("a different WeChat account scanned the code. This connection belongs to the account it was created with; scan with that one, or add the other account as a new connection in Javis.");
        }
        this.client = client;
        this.save();
        job.done = true;
        this.state = "connecting";
        this.error = "";
        this.attempt = 0;
        await this.open();
      }).catch((e) => {
        job.done = true;
        job.error = e && e.message ? e.message : String(e);
        if (this.state === "connecting") this.failed(e);
        reject(e);
      });
    });
    first.catch(() => {});
    return first.then(() => reloginView(job));
  }

  close() {
    this.closed = true;
    this.loopId += 1;
    if (this.saveTimer) clearTimeout(this.saveTimer);
    // No sign-out: the web session must survive a restart of Javis.
    if (this.state === "open") this.save();
    this.store.flush();
  }
}

function reloginView(job) {
  return {
    state: job.scanned ? "scanned, waiting for Confirm on the phone" : "waiting for the scan",
    qr_image_url: qrImageUrl(job.uuid),
    seconds_left: Math.max(0, Math.round((job.until - Date.now()) / 1000)),
    how: "Show qr_image_url to the owner as an image (or as a link to open on another screen). They scan it with the "
      + "camera inside WeChat on the phone that owns this account and tap Confirm. WeChat does not accept this code "
      + "from a saved picture. Then call wechat_status to see whether it worked.",
  };
}

const EXT = {
  "image/jpeg": ".jpg", "image/png": ".png", "image/gif": ".gif", "image/webp": ".webp", "image/bmp": ".bmp",
  "audio/mp3": ".mp3", "audio/mpeg": ".mp3", "video/mp4": ".mp4", "application/pdf": ".pdf",
};

function mediaName(id, media, type) {
  const base = String(id).replace(/[^A-Za-z0-9_-]/g, "").slice(0, 40) || String(Date.now());
  let ext = EXT[type] || "";
  if (!ext && media.kind === "file") {
    const m = /\.([A-Za-z0-9]{1,6})$/.exec(String(media.file_name || ""));
    ext = m ? "." + m[1].toLowerCase() : "";
  }
  if (!ext) ext = { image: ".jpg", voice: ".mp3", video: ".mp4" }[media.kind] || "";
  return base + ext;
}

function prune(dir) {
  try {
    const files = fs.readdirSync(dir).map((f) => ({ f, t: fs.statSync(path.join(dir, f)).mtimeMs })).sort((a, b) => b.t - a.t);
    for (const x of files.slice(KEEP_MEDIA)) fs.rmSync(path.join(dir, x.f), { force: true });
  } catch {
    // a missed cleanup only costs disk space
  }
}

// --- helpers for the tools -----------------------------------------------------------------------------------

const clampInt = (v, lo, hi, dflt) => {
  const n = Math.floor(Number(v));
  return Number.isFinite(n) ? Math.min(hi, Math.max(lo, n)) : dflt;
};

const iso = (ts) => (ts ? new Date(ts * 1000).toISOString() : null);

function chatIdFrom(input) {
  const id = String(input || "").trim();
  if (!id) throw new Error("chat_id is required");
  if (!/^[A-Za-z0-9_]{1,64}$/.test(id)) throw new Error("chat_id must be an id from wechat_list_chats or wechat_search_chats");
  return id;
}

function chatView(s, c) {
  return {
    chat_id: c.id,
    name: s.store.nameOf(c.id),
    is_group: !!c.is_group,
    unread: c.unread || 0,
    last_time: iso(c.last_ts),
    last_message: c.last_text ? `${c.last_from_me ? "me: " : ""}${c.last_text}` : "",
  };
}

function msgView(s, chatId, r) {
  return {
    id: r.id,
    time: iso(r.ts),
    from: r.from_me ? "me" : r.sender || s.store.nameOf(chatId),
    chat_id: chatId,
    type: r.type,
    text: r.text,
  };
}

// A path inside this account's outbox, or an error. The model cannot point this tool at any other file on the
// machine (a key, a database, the session itself): only what Javis put in the outbox can leave.
function outboxFile(s, p) {
  const box = fs.realpathSync(s.d.outbox);
  let real;
  try {
    real = fs.realpathSync(path.resolve(box, String(p || "")));
  } catch {
    throw new Error("file not found in the outbox folder");
  }
  if (!real.startsWith(box + path.sep)) throw new Error("only files inside the outbox folder can be sent");
  const st = fs.statSync(real);
  if (!st.isFile()) throw new Error("not a file");
  if (st.size > MAX_MEDIA) throw new Error("the file is over 16 MB");
  return real;
}

// One message out, with every brake: a chat of the current sign-in, known chat or explicit first contact, send
// limits and a pause first. `send(client, user)` does the actual call and returns {id, local_id}.
async function guardedSend(s, a, type, text, send) {
  const chatId = chatIdFrom(a.chat_id);
  const isGroup = isGroupId(chatId);
  if (!isGroup && !isPersonId(chatId) && chatId !== "filehelper") throw new Error("this chat cannot be written to");
  const client = await s.ready();
  const user = s.store.userFor(chatId);
  if (!user) {
    throw new Error("this chat is not part of the current WeChat sign-in. Find it again with wechat_search_chats: the id of a contact changes when they change their name, and after a new sign-in for contacts that look identical.");
  }
  const chat = s.store.chats[chatId];
  // "New" = this person never wrote to this account since it was connected. Cold messages are what gets accounts
  // banned, so they need an explicit flag and have their own daily cap.
  const isNew = isPersonId(chatId) && !(chat && chat.seen_incoming);
  if (isNew && !a.first_contact) {
    throw new Error("this person has not written to this account since it was connected. Only if the owner explicitly asked to message them, repeat with first_contact=true.");
  }
  // A reply to someone who wrote in the last 24 hours (customer care) gets a higher per-minute allowance.
  const isReply = !isNew && !!chat && Date.now() / 1000 - (chat.last_in_ts || 0) < 86400;
  const blocked = s.budget.check(isNew, isReply);
  if (blocked) throw new Error(blocked);
  // WeChat Web has no "typing..." to show; the pause alone keeps the pace of a person.
  await sleep(s.budget.waitMs() + LIMITS.pace * Math.min(isReply ? 3000 : 5000, 600 + String(text || "").length * 30 + Math.floor(Math.random() * 600)));
  const forget = s.store.expectEcho(user, type, text);
  let res;
  try {
    res = await send(client, user);
  } catch (e) {
    if (e instanceof LoggedOut) s.ended(e);
    throw e;
  } finally {
    forget();
  }
  s.budget.record(isNew);
  s.store.addSent(user, res.id || res.local_id, type, text);
  return { ok: true, chat_id: chatId, message_id: res.id || undefined, to: s.store.nameOf(chatId) };
}

const READ = { readOnlyHint: true, openWorldHint: true };

export const TOOLS = [
  {
    name: "wechat_status",
    description: "Show whether the personal WeChat account is connected, which account it is, and today's sending limits. Call this first when a WeChat tool fails.",
    inputSchema: { type: "object", properties: {} },
    annotations: READ,
    run: async (s) => {
      if (s.settled) await Promise.race([s.settled, sleep(5000)]);
      const b = s.budget.fresh();
      const user = s.client && s.client.s.user;
      const r = s.relogin;
      return {
        state: s.state,
        error: s.error || undefined,
        account: s.client && s.client.s.uin ? String(s.client.s.uin) : undefined,
        name: user ? plain(user.NickName).trim() : undefined,
        contacts_known: s.store.users.size,
        chats_known: Object.keys(s.store.chats).length,
        sent_today: b.sent,
        limits: {
          per_minute: LIMITS.perMinute, replies_per_minute: LIMITS.perMinuteReply, per_day: LIMITS.perDay,
          new_chats_per_day: LIMITS.newPerDay,
        },
        relogin: r && !r.done && r.until > Date.now() ? reloginView(r) : r && r.error ? { failed: r.error } : undefined,
        version: VERSION,
      };
    },
  },
  {
    name: "wechat_list_chats",
    description: "List WeChat chats (people and groups) that had messages since this account was connected, newest first, with unread counts and the last message. WeChat Web gives no older history. To find a contact with no message yet, use wechat_search_chats.",
    inputSchema: {
      type: "object",
      properties: {
        limit: { type: "integer", description: "how many chats, 1-100 (default 20)" },
        unread_only: { type: "boolean", description: "only chats with unread messages" },
        groups: { type: "string", enum: ["all", "only", "none"], description: "include groups (default all)" },
      },
    },
    annotations: READ,
    run: async (s, a) => {
      let list = Object.values(s.store.chats).filter((c) => c && c.id);
      if (a.unread_only) list = list.filter((c) => (c.unread || 0) > 0);
      if (a.groups === "only") list = list.filter((c) => c.is_group);
      if (a.groups === "none") list = list.filter((c) => !c.is_group);
      list.sort((x, y) => (y.last_ts || 0) - (x.last_ts || 0));
      return { chats: list.slice(0, clampInt(a.limit, 1, 100, 20)).map((c) => chatView(s, c)) };
    },
  },
  {
    name: "wechat_search_chats",
    description: "Find WeChat contacts, groups or chats by name (the name the owner gave the contact, or their nickname). Use it to get the chat_id before reading or sending. If several match, ask the owner which one.",
    inputSchema: {
      type: "object",
      properties: { query: { type: "string", description: "part of a contact or group name" }, limit: { type: "integer" } },
      required: ["query"],
    },
    annotations: READ,
    run: async (s, a) => {
      const q = String(a.query || "").trim().toLowerCase();
      if (!q) throw new Error("query is required");
      const hits = new Map();
      for (const u of s.store.users.keys()) {
        if (s.store.skipUser(u) || !u.startsWith("@")) continue;
        const id = s.store.idFor(u);
        const name = s.store.nameOf(id);
        if (name.toLowerCase().includes(q)) hits.set(id, s.store.chats[id] ? chatView(s, s.store.chats[id]) : { chat_id: id, name, is_group: isGroupId(id), unread: 0 });
      }
      for (const c of Object.values(s.store.chats)) {
        if (!hits.has(c.id) && s.store.nameOf(c.id).toLowerCase().includes(q)) hits.set(c.id, { ...chatView(s, c), in_current_sign_in: !!s.store.userFor(c.id) });
      }
      const list = [...hits.values()].sort((x, y) => String(y.last_time || "").localeCompare(String(x.last_time || "")));
      return { connection: s.state, matches: list.slice(0, clampInt(a.limit, 1, 50, 10)) };
    },
  },
  {
    name: "wechat_get_messages",
    description: "Read the latest messages of one WeChat chat (oldest first), as far back as this account's connection saw them. Media shows as a label such as [image].",
    inputSchema: {
      type: "object",
      properties: {
        chat_id: { type: "string", description: "chat id from wechat_list_chats or wechat_search_chats" },
        limit: { type: "integer", description: "1-100 (default 30)" },
        before_id: { type: "string", description: "page back: only messages older than this message id" },
      },
      required: ["chat_id"],
    },
    annotations: READ,
    run: async (s, a) => {
      const chatId = chatIdFrom(a.chat_id);
      let list = s.store.messages(chatId);
      if (a.before_id) {
        const i = list.findIndex((r) => r.id === a.before_id);
        if (i >= 0) list = list.slice(0, i);
      }
      const limit = clampInt(a.limit, 1, 100, 30);
      return {
        chat: s.store.chats[chatId] ? chatView(s, s.store.chats[chatId]) : { chat_id: chatId, name: s.store.nameOf(chatId) },
        messages: list.slice(-limit).map((r) => msgView(s, chatId, r)),
        more_before: list.length > limit,
      };
    },
  },
  {
    name: "wechat_get_new_messages",
    description: "Read messages received across all WeChat chats in the last N minutes (default 60), oldest first. Good for 'what came in on WeChat'.",
    inputSchema: {
      type: "object",
      properties: {
        since_minutes: { type: "integer", description: "1-10080 (default 60)" },
        include_mine: { type: "boolean", description: "also include messages the owner sent" },
        limit: { type: "integer", description: "1-200 (default 50)" },
      },
    },
    annotations: READ,
    run: async (s, a) => {
      const since = Math.floor(Date.now() / 1000) - clampInt(a.since_minutes, 1, 10080, 60) * 60;
      const out = [];
      for (const c of Object.values(s.store.chats)) {
        if (!c || (c.last_ts || 0) < since) continue;
        for (const r of s.store.messages(c.id)) {
          if (r.ts >= since && (a.include_mine || !r.from_me)) out.push({ ...msgView(s, c.id, r), chat: s.store.nameOf(c.id), _ts: r.ts });
        }
      }
      out.sort((x, y) => x._ts - y._ts);
      const limit = clampInt(a.limit, 1, 200, 50);
      return { connection: s.state, messages: out.slice(-limit).map(({ _ts, ...m }) => m), more: out.length > limit };
    },
  },
  {
    name: "wechat_mark_read",
    description: "Mark a WeChat chat as read (the unread badge on the owner's phone clears).",
    inputSchema: { type: "object", properties: { chat_id: { type: "string" } }, required: ["chat_id"] },
    annotations: { readOnlyHint: false, destructiveHint: false, openWorldHint: true },
    run: async (s, a) => {
      const chatId = chatIdFrom(a.chat_id);
      const client = await s.ready();
      const user = s.store.userFor(chatId);
      if (!user) throw new Error("this chat is not part of the current WeChat sign-in");
      await client.statusNotify(1, user);
      if (s.store.chats[chatId]) {
        s.store.chats[chatId].unread = 0;
        s.store.touchMeta();
      }
      return { ok: true };
    },
  },
  {
    name: "wechat_send_message",
    description: "Send ONE text message from the owner's personal WeChat to one chat, only when the owner asked for this exact message. Never use it for bulk, promotional or repeated messages: WeChat bans accounts for that. Messaging someone who has not written to this account since it was connected needs first_contact=true, which is only for when the owner explicitly named that person.",
    inputSchema: {
      type: "object",
      properties: {
        chat_id: { type: "string", description: "chat id from wechat_list_chats or wechat_search_chats" },
        text: { type: "string", description: "the message, 1-2000 characters" },
        first_contact: { type: "boolean", description: "true only if the owner explicitly asked to message this person and they have not written yet" },
      },
      required: ["chat_id", "text"],
    },
    annotations: { readOnlyHint: false, destructiveHint: true, openWorldHint: true },
    run: async (s, a) => {
      const text = String(a.text || "");
      if (!text.trim()) throw new Error("text is empty");
      if (text.length > 2000) throw new Error("text is longer than 2000 characters; send less");
      return guardedSend(s, a, "text", text, (client, user) => client.sendText(user, text));
    },
  },
  {
    name: "wechat_send_file",
    description: "Send ONE image or file from the owner's personal WeChat to one chat. The file must already be in this account's outbox folder (Javis's inbox channel copies it there); other paths are refused. Same rules as wechat_send_message.",
    inputSchema: {
      type: "object",
      properties: {
        chat_id: { type: "string" },
        path: { type: "string", description: "a file inside the outbox folder, 16 MB at most" },
        first_contact: { type: "boolean" },
      },
      required: ["chat_id", "path"],
    },
    annotations: { readOnlyHint: false, destructiveHint: true, openWorldHint: true },
    run: async (s, a) => {
      const file = outboxFile(s, a.path);
      const name = path.basename(file);
      const ext = path.extname(file).toLowerCase();
      const type = [".jpg", ".jpeg", ".png", ".bmp"].includes(ext) ? "image" : ext === ".mp4" ? "video" : ext === ".gif" ? "sticker" : "file";
      const label = type === "file" ? `[file: ${name}]` : `[${type}]`;
      return guardedSend(s, a, type, label, async (client, user) => client.sendMedia(user, await client.uploadMedia(fs.readFileSync(file), name, user)));
    },
  },
  {
    name: "wechat_relogin",
    description: "Sign the SAME WeChat account in again after WeChat ended its web session (wechat_status says logged_out). Returns a QR code picture address to show the owner, who scans it with WeChat on their phone and taps Confirm. Sends nothing to anyone. Calling it again while a code is waiting returns that same code.",
    inputSchema: { type: "object", properties: {} },
    annotations: { readOnlyHint: false, destructiveHint: false, openWorldHint: true },
    run: async (s) => {
      if (s.settled) await Promise.race([s.settled, sleep(5000)]);
      return s.startRelogin();
    },
  },
  {
    name: "wechat_get_updates",
    description: "For Javis's inbox channel: every message that arrived or was sent since sequence number after_seq, oldest first, each marked from_me and by_javis. Without after_seq it only returns the latest sequence number to start from.",
    inputSchema: {
      type: "object",
      properties: { after_seq: { type: "integer" }, limit: { type: "integer", description: "1-100 (default 50)" } },
    },
    annotations: READ,
    run: async (s, a) => {
      if (s.settled) await Promise.race([s.settled, sleep(5000)]);
      const latest = s.store.seq;
      const base = { latest_seq: latest, connection: s.state, error: s.error || undefined };
      if (a.after_seq === undefined || a.after_seq === null || a.after_seq === "") return { ...base, events: [] };
      const after = Math.floor(Number(a.after_seq));
      if (!Number.isFinite(after) || after > latest) return { ...base, events: [], reset: true };
      const ring = s.store.events;
      const missed = ring.length > 0 && after < ring[0].seq - 1;
      const limit = clampInt(a.limit, 1, 100, 50);
      const out = [];
      for (const ev of ring) {
        if (ev.seq <= after) continue;
        const r = s.store.recordOf(ev.chat, ev.id);
        if (!r) continue;
        // a customer's image or voice note still downloading: stop here, it comes on the next call (20 s at most)
        if (r.media_pending && Date.now() - r.media_pending < 20000) break;
        out.push({
          seq: ev.seq, ...msgView(s, ev.chat, r), chat_name: s.store.nameOf(ev.chat), is_group: isGroupId(ev.chat),
          is_person: isPersonId(ev.chat), from_me: r.from_me, by_javis: !!r.by_javis, media: r.media || undefined,
        });
        if (out.length >= limit) break;
      }
      return { ...base, events: out, missed: missed || undefined };
    },
  },
];

// --- JSON-RPC over stdio ---------------------------------------------------------------------------------------

export function serve() {
  const session = new Session();
  const send = (obj) => process.stdout.write(JSON.stringify(obj) + "\n");

  async function handle(m) {
    const { method, params } = m;
    if (method === "initialize") {
      return {
        protocolVersion: (params && params.protocolVersion) || "2025-06-18",
        capabilities: { tools: {} },
        serverInfo: { name: "javis-wechat", version: VERSION },
      };
    }
    if (method === "ping") return {};
    if (method === "tools/list") {
      return { tools: TOOLS.map(({ name, description, inputSchema, annotations }) => ({ name, description, inputSchema, annotations })) };
    }
    if (method === "tools/call") {
      const t = TOOLS.find((x) => x.name === (params && params.name));
      if (!t) throw Object.assign(new Error(`unknown tool ${params && params.name}`), { code: -32602 });
      try {
        const data = await t.run(session, (params && params.arguments) || {});
        return { content: [{ type: "text", text: JSON.stringify(data, null, 1) }] };
      } catch (e) {
        return { content: [{ type: "text", text: "Error: " + (e && e.message ? e.message : String(e)) }], isError: true };
      }
    }
    if (m.id === undefined) return undefined;   // notifications need no answer
    throw Object.assign(new Error(`unsupported method ${method}`), { code: -32601 });
  }

  let buf = "";
  let pending = 0;
  let closed = false;
  const shutdown = () => {
    session.close();
    setTimeout(() => process.exit(0), 300);
  };
  const maybeExit = () => {
    if (closed && pending === 0) shutdown();
  };
  process.stdin.setEncoding("utf8");
  process.stdin.on("data", (chunk) => {
    buf += chunk;
    let i;
    while ((i = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, i).trim();
      buf = buf.slice(i + 1);
      if (!line) continue;
      let m;
      try {
        m = JSON.parse(line);
      } catch {
        send({ jsonrpc: "2.0", id: null, error: { code: -32700, message: "parse error" } });
        continue;
      }
      pending += 1;
      handle(m).then(
        (result) => {
          if (m.id !== undefined && result !== undefined) send({ jsonrpc: "2.0", id: m.id, result });
        },
        (e) => {
          if (m.id !== undefined) send({ jsonrpc: "2.0", id: m.id, error: { code: e.code || -32603, message: e.message } });
        },
      ).finally(() => {
        pending -= 1;
        maybeExit();
      });
    }
  });
  process.stdin.on("end", () => {
    closed = true;
    maybeExit();
  });
  for (const sig of ["SIGTERM", "SIGINT"]) process.on(sig, shutdown);
  process.stderr.write(`javis-wechat ${VERSION} mcp\n`);
  session.start();
}
