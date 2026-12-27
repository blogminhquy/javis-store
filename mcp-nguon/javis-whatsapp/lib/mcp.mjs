// `javis-whatsapp mcp`: an MCP server (stdio, JSON-RPC one object per line) over the session `login` saved.
// It keeps one WhatsApp socket open while Javis runs it, reconnects after network drops, and stops for good when
// WhatsApp logs the device out, bans the number, or another process takes the session.
import fs from "node:fs";
import path from "node:path";
import { DisconnectReason, generateMessageIDV2, isJidGroup, jidNormalizedUser } from "@whiskeysockets/baileys";
import { openSocket, statusOf, VERSION } from "./connect.mjs";
import { LIMITS, SendBudget } from "./limits.mjs";
import { makeLogger } from "./logger.mjs";
import { fetchStored } from "./media.mjs";
import { dirs, takeLock } from "./paths.mjs";
import { phoneOf, skipJid, Store } from "./store.mjs";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const BACKOFF = [2000, 5000, 15000, 30000, 60000];

class Session {
  constructor() {
    this.d = dirs();
    this.store = new Store(this.d.store);
    this.budget = new SendBudget(this.d.store);
    this.logger = makeLogger();
    this.sent = new Map();   // id -> message proto, for WhatsApp's retry requests
    this.sock = null;
    this.state = "starting";
    this.error = "";
    this.me = null;
    this.attempt = 0;
    this.waiters = [];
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
      // instead of opening a second socket that would push the first one off.
      this.stop("busy", lock.pid
        ? `this WhatsApp session is open in another process (pid ${lock.pid}); only one may hold it. Retrying every 10 seconds.`
        : `could not lock the session: ${lock.error}`);
      if (lock.pid) setTimeout(() => this.start(), 10000).unref();
      return;
    }
    this.state = "starting";
    this.connect().catch((e) => this.retry(`could not start: ${e.message}`));
  }

  async connect() {
    const { sock, state } = await openSocket({
      authDir: this.d.auth, store: this.store, logger: this.logger, sent: this.sent, needSession: true,
      mediaDir: this.d.media,
    });
    if (!sock) {
      this.stop("not_signed_in", "not signed in. In Javis: Connections, WhatsApp personal, Connect, and scan the QR code.");
      return;
    }
    this.sock = sock;
    this.state = "connecting";
    this.settle();
    sock.ev.on("connection.update", (u) => {
      if (this.sock !== sock) return;
      if (u.qr) {
        // a saved session never asks for a QR; if it does, the device was unlinked
        this.stop("logged_out", "WhatsApp asked for a new QR: this device was unlinked. Connect again in Javis.");
        sock.end(undefined).catch(() => {});
        return;
      }
      if (u.connection === "open") {
        this.state = "open";
        this.error = "";
        this.attempt = 0;
        this.me = sock.user || state.creds.me || null;
        this.waiters.splice(0).forEach((w) => w());
        sock.groupFetchAllParticipating().then((g) => this.store.setGroupNames(g)).catch(() => {});
        return;
      }
      if (u.connection !== "close") return;
      const code = statusOf(u.lastDisconnect);
      this.sock = null;
      if (code === DisconnectReason.loggedOut) {
        return this.stop("logged_out", "WhatsApp logged this device out (it was removed from Linked devices, or the phone was offline for about 14 days). Connect again in Javis.");
      }
      if (code === DisconnectReason.forbidden) {
        return this.stop("forbidden", "WhatsApp refused this account (403): the number may be restricted or banned. Open WhatsApp on the phone to see the notice. Do not reconnect in a loop.");
      }
      if (code === DisconnectReason.connectionReplaced) {
        return this.stop("replaced", "another process opened this WhatsApp session, so this one stepped back. Restart the connection in Javis if that was not intended.");
      }
      this.retry(`connection closed (code ${code || "?"})`);
    });
  }

  retry(reason) {
    if (["logged_out", "forbidden", "replaced", "busy", "not_signed_in"].includes(this.state)) return;
    this.state = "reconnecting";
    this.error = reason;
    this.settle();
    const wait = BACKOFF[Math.min(this.attempt, BACKOFF.length - 1)];
    this.attempt += 1;
    setTimeout(() => this.connect().catch((e) => this.retry(`could not reconnect: ${e.message}`)), wait).unref();
  }

  stop(state, error) {
    this.state = state;
    this.error = error;
    this.settle();
    this.waiters.splice(0).forEach((w) => w());
  }

  async ready(ms = 25000) {
    if (this.state === "open" && this.sock) return this.sock;
    if (!["starting", "connecting", "reconnecting"].includes(this.state)) throw new Error(this.error || this.state);
    await Promise.race([new Promise((r) => this.waiters.push(r)), sleep(ms)]);
    if (this.state === "open" && this.sock) return this.sock;
    throw new Error(this.error || "WhatsApp is not connected yet, try again in a moment");
  }

  close() {
    this.store.flush();
    if (this.sock) this.sock.end(undefined).catch(() => {});
  }
}

// --- helpers for the tools -----------------------------------------------------------------------------------

const clampInt = (v, lo, hi, dflt) => {
  const n = Math.floor(Number(v));
  return Number.isFinite(n) ? Math.min(hi, Math.max(lo, n)) : dflt;
};

const iso = (ts) => (ts ? new Date(ts * 1000).toISOString() : null);

// "84912345678", "+84 912 345 678", "84912345678@s.whatsapp.net" or a group id -> a chat id.
function chatIdFrom(session, input) {
  const raw = String(input || "").trim();
  if (!raw) throw new Error("chat_id is required");
  if (raw.includes("@")) {
    const id = session.store.canonical(raw);
    if (skipJid(id)) throw new Error("status updates, broadcast lists and channels are not supported");
    return id;
  }
  const digits = raw.replace(/[^\d]/g, "");
  if (raw.trim().startsWith("0") || digits.length < 8) {
    throw new Error("write the phone number with its country code and no leading 0, for example 84912345678");
  }
  return `${digits}@s.whatsapp.net`;
}

function chatView(session, c) {
  return {
    chat_id: c.id,
    name: session.store.nameOf(c.id),
    phone: phoneOf(c.id) || undefined,
    is_group: !!c.is_group,
    unread: c.unread || 0,
    last_time: iso(c.last_ts),
    last_message: c.last_text ? `${c.last_from_me ? "me: " : ""}${c.last_text}` : "",
  };
}

const albumItems = (session, chatId, id) => session.store.messages(chatId).filter((r) => r.album_id === id);

function msgView(session, chatId, r) {
  return {
    id: r.id,
    time: iso(r.ts),
    from: r.from_me ? "me" : session.store.nameOf(r.sender),
    from_id: r.from_me ? undefined : r.sender,
    chat_id: chatId,
    type: r.type,
    text: r.text,
    reply_to: r.reply_to,
    edited: r.edited || undefined,
    // never the key or the address of the file: only what the reader needs to ask for it
    file: r.file ? { name: r.file.name, mimetype: r.file.mimetype, size: r.file.size } : undefined,
    album_id: r.album_id,
    album_items: r.type === "album" ? albumItems(session, chatId, r.id).map((x) => x.id) : undefined,
  };
}

const MIME = {
  ".pdf": "application/pdf", ".doc": "application/msword", ".xls": "application/vnd.ms-excel",
  ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  ".txt": "text/plain", ".csv": "text/csv", ".zip": "application/zip", ".mp4": "video/mp4", ".gif": "image/gif",
};
const MAX_FILE = 16 * 1024 * 1024;
const MAX_ALBUM = 30;   // pictures of one album per download
const MEDIA_TYPES = new Set(["image", "video", "voice", "audio", "file"]);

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
  if (st.size > MAX_FILE) throw new Error("the file is over 16 MB");
  return real;
}

// One message out: known chat or explicit first contact, any cap the owner set (none by default), a pause and
// "typing..." first, and an id chosen here so the echo WhatsApp sends back is recognised as Javis's own.
async function guardedSend(s, a, content, typedChars) {
  const chatId = chatIdFrom(s, a.chat_id);
  const isGroup = !!isJidGroup(chatId);
  const chat = s.store.chats[chatId];
  if (isGroup && !chat) throw new Error("this group is not known to this device");
  // "New" = this person never wrote to this number. Cold messages are what gets numbers banned, so they need an
  // explicit flag (and count against a daily cap only when the owner set one).
  const isNew = !isGroup && !(chat && chat.seen_incoming);
  if (isNew && !a.first_contact) {
    throw new Error("this person has never written to this number. Only if the owner explicitly asked to message them, repeat with first_contact=true.");
  }
  // A reply to someone who wrote in the last 24 hours (customer care): a shorter "typing...", and its own optional cap.
  const isReply = !isNew && !!chat && Date.now() / 1000 - (chat.last_in_ts || 0) < 86400;
  const blocked = s.budget.check(isNew, isReply);
  if (blocked) throw new Error(blocked);
  const sock = await s.ready();
  if (isNew) {
    const [hit] = (await sock.onWhatsApp(phoneOf(chatId) || chatId)) || [];
    if (!hit || !hit.exists) throw new Error("this number has no WhatsApp account");
  }
  let quoted;
  if (a.reply_to_id) {
    const r = s.store.messages(chatId).find((m) => m.id === a.reply_to_id);
    if (!r) throw new Error("reply_to_id is not a message of this chat");
    quoted = { key: r.key, message: { conversation: r.text } };
  }
  await sleep(s.budget.waitMs());
  try {
    await sock.sendPresenceUpdate("composing", chatId);
    await sleep(Math.min(isReply ? 4000 : 6000, 1200 + typedChars * 35 + Math.floor(Math.random() * 800)));
    await sock.sendPresenceUpdate("paused", chatId);
  } catch {
    // presence is cosmetic
  }
  const messageId = generateMessageIDV2(sock.user && sock.user.id);
  s.store.javisIds.add(messageId);
  if (s.store.javisIds.size > 500) s.store.javisIds.delete(s.store.javisIds.values().next().value);
  const res = await sock.sendMessage(chatId, content(), quoted ? { quoted, messageId } : { messageId });
  s.budget.record(isNew);
  if (res && res.key && res.key.id) {
    s.sent.set(res.key.id, res.message);
    if (s.sent.size > 200) s.sent.delete(s.sent.keys().next().value);
    s.store.add(res, "sent");
  }
  return { ok: true, chat_id: chatId, message_id: res && res.key ? res.key.id : undefined, to: s.store.nameOf(chatId) };
}

const READ = { readOnlyHint: true, openWorldHint: true };

const TOOLS = [
  {
    name: "whatsapp_status",
    description: "Show whether the personal WhatsApp account is connected, which number it is, and how many messages went out today, with any sending caps set on this machine (none by default). Call this first when a WhatsApp tool fails.",
    inputSchema: { type: "object", properties: {} },
    annotations: READ,
    run: async (s) => {
      if (s.settled) await Promise.race([s.settled, sleep(5000)]);
      const b = s.budget.fresh();
      return {
        state: s.state,
        error: s.error || undefined,
        number: s.me ? phoneOf(jidNormalizedUser(s.me.id)) : undefined,
        name: s.me ? s.me.name || s.me.notify : undefined,
        chats_known: Object.keys(s.store.chats).length,
        sent_today: b.sent,
        // null = no cap (the default). Pacing always applies: a gap between messages and "typing..." before each.
        limits: {
          per_minute: LIMITS.perMinute || null, replies_per_minute: LIMITS.perMinuteReply || null,
          per_day: LIMITS.perDay || null, new_chats_per_day: LIMITS.newPerDay || null,
          min_gap_seconds: LIMITS.minGapMs / 1000,
        },
        version: VERSION,
      };
    },
  },
  {
    name: "whatsapp_list_chats",
    description: "List recent WhatsApp chats (people and groups), newest first, with unread counts and the last message. Only chats this device has seen since it was linked are known.",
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
      let list = Object.values(s.store.chats).filter((c) => c && c.id && !skipJid(c.id));
      if (a.unread_only) list = list.filter((c) => (c.unread || 0) > 0);
      if (a.groups === "only") list = list.filter((c) => c.is_group);
      if (a.groups === "none") list = list.filter((c) => !c.is_group);
      list.sort((x, y) => (y.last_ts || 0) - (x.last_ts || 0));
      return { chats: list.slice(0, clampInt(a.limit, 1, 100, 20)).map((c) => chatView(s, c)) };
    },
  },
  {
    name: "whatsapp_search_chats",
    description: "Find WhatsApp chats or contacts by name or phone digits. Use it to get the chat_id before reading or sending. If several match, ask the owner which one.",
    inputSchema: {
      type: "object",
      properties: { query: { type: "string", description: "part of a name, group name or phone number" }, limit: { type: "integer" } },
      required: ["query"],
    },
    annotations: READ,
    run: async (s, a) => {
      const q = String(a.query || "").trim().toLowerCase();
      if (!q) throw new Error("query is required");
      const digits = q.replace(/[^\d]/g, "");
      const ids = new Set([...Object.keys(s.store.chats), ...Object.keys(s.store.contacts)]);
      const hits = [];
      for (const id of ids) {
        if (skipJid(id)) continue;
        const name = s.store.nameOf(id).toLowerCase();
        if (name.includes(q) || (digits.length >= 4 && phoneOf(id).includes(digits))) {
          hits.push(s.store.chats[id] ? chatView(s, s.store.chats[id]) : { chat_id: id, name: s.store.nameOf(id), phone: phoneOf(id) || undefined, is_group: !!isJidGroup(id), unread: 0 });
        }
      }
      hits.sort((x, y) => String(y.last_time || "").localeCompare(String(x.last_time || "")));
      return { matches: hits.slice(0, clampInt(a.limit, 1, 50, 10)) };
    },
  },
  {
    name: "whatsapp_get_messages",
    description: "Read the latest messages of one WhatsApp chat (oldest first). Media shows as a label such as [image] with its caption; to open it, use whatsapp_read_media with the message id (an album's own id gives all of its pictures).",
    inputSchema: {
      type: "object",
      properties: {
        chat_id: { type: "string", description: "chat id from list/search, or a phone number with country code" },
        limit: { type: "integer", description: "1-100 (default 30)" },
        before_id: { type: "string", description: "page back: only messages older than this message id" },
      },
      required: ["chat_id"],
    },
    annotations: READ,
    run: async (s, a) => {
      const chatId = chatIdFrom(s, a.chat_id);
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
    name: "whatsapp_download_media",
    description: "For Javis itself: download the image, file, voice note or video of one message (or every picture of an album) to this account's own folder. To read media in a chat, call whatsapp_read_media instead, which puts the files in the brain where they can be opened.",
    inputSchema: {
      type: "object",
      properties: {
        chat_id: { type: "string", description: "chat id from list/search, or a phone number with country code" },
        message_id: { type: "string", description: "id of a message with a file, or of an [album]" },
      },
      required: ["chat_id", "message_id"],
    },
    annotations: READ,
    run: async (s, a) => {
      const chatId = chatIdFrom(s, a.chat_id);
      const rec = s.store.recordOf(chatId, String(a.message_id || ""));
      if (!rec) throw new Error("no such message in this chat (only the newest 300 messages of a chat are kept)");
      const wanted = rec.type === "album" ? albumItems(s, chatId, rec.id) : [rec];
      if (!wanted.length) throw new Error("the pictures of this album have not arrived yet, try again in a moment");
      if (rec.type !== "album" && !rec.file && !rec.media && !MEDIA_TYPES.has(rec.type)) throw new Error("this message has no file");
      if (rec.deleted) throw new Error("the sender deleted this message");
      // files already on disk need no connection
      const sock = wanted.every((r) => r.media && fs.existsSync(r.media)) ? null : await s.ready();
      const files = [];
      const failed = [];
      for (const r of wanted.slice(0, MAX_ALBUM)) {
        try {
          const file = await fetchStored(r, s.d.media, sock, s.logger, s.getMedia);
          s.store.markDirty(chatId);
          files.push({ ...msgView(s, chatId, r), path: file, bytes: fs.statSync(file).size });
        } catch (e) {
          failed.push({ id: r.id, error: e.message });
        }
      }
      if (!files.length) throw new Error(failed[0].error);
      const rest = wanted.slice(MAX_ALBUM).map((r) => r.id);
      return { chat_id: chatId, files, failed: failed.length ? failed : undefined, not_downloaded: rest.length ? rest : undefined };
    },
  },
  {
    name: "whatsapp_get_new_messages",
    description: "Read messages received across all WhatsApp chats in the last N minutes (default 60), oldest first. Good for 'what came in on WhatsApp'.",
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
        if (!c || (c.last_ts || 0) < since || skipJid(c.id)) continue;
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
    name: "whatsapp_check_number",
    description: "Check whether a phone number has WhatsApp. Read only, sends nothing.",
    inputSchema: { type: "object", properties: { phone: { type: "string", description: "with country code, e.g. 84912345678" } }, required: ["phone"] },
    annotations: READ,
    run: async (s, a) => {
      const id = chatIdFrom(s, a.phone);
      if (isJidGroup(id)) throw new Error("that is a group, not a phone number");
      const sock = await s.ready();
      const [hit] = (await sock.onWhatsApp(phoneOf(id))) || [];
      return { phone: phoneOf(id), on_whatsapp: !!(hit && hit.exists), chat_id: hit && hit.exists ? s.store.canonical(hit.jid) : undefined, known_chat: !!s.store.chats[id] };
    },
  },
  {
    name: "whatsapp_mark_read",
    description: "Mark a WhatsApp chat as read (the sender sees blue ticks if they have read receipts on).",
    inputSchema: { type: "object", properties: { chat_id: { type: "string" } }, required: ["chat_id"] },
    annotations: { readOnlyHint: false, destructiveHint: false, openWorldHint: true },
    run: async (s, a) => {
      const chatId = chatIdFrom(s, a.chat_id);
      const sock = await s.ready();
      const keys = s.store.messages(chatId).filter((r) => !r.from_me).slice(-20).map((r) => r.key);
      if (keys.length) await sock.readMessages(keys);
      if (s.store.chats[chatId]) {
        s.store.chats[chatId].unread = 0;
        s.store.touchMeta();
      }
      return { ok: true, marked: keys.length };
    },
  },
  {
    name: "whatsapp_send_message",
    description: "Send ONE text message from the owner's personal WhatsApp to one chat, only when the owner asked for this exact message. Never use it for bulk, promotional or repeated messages: WhatsApp bans numbers for that. Messaging someone who never wrote to this number needs first_contact=true, which is only for when the owner explicitly named that new person.",
    inputSchema: {
      type: "object",
      properties: {
        chat_id: { type: "string", description: "chat id from list/search, or a phone number with country code" },
        text: { type: "string", description: "the message, 1-4000 characters" },
        reply_to_id: { type: "string", description: "optional: id of a message in this chat to quote" },
        first_contact: { type: "boolean", description: "true only if the owner explicitly asked to message this person and there is no chat with them yet" },
      },
      required: ["chat_id", "text"],
    },
    annotations: { readOnlyHint: false, destructiveHint: true, openWorldHint: true },
    run: async (s, a) => {
      const text = String(a.text || "");
      if (!text.trim()) throw new Error("text is empty");
      if (text.length > 4000) throw new Error("text is longer than 4000 characters; send less");
      return guardedSend(s, a, () => ({ text }), text.length);
    },
  },
  {
    name: "whatsapp_send_file",
    description: "Send ONE image or file from the owner's personal WhatsApp to one chat. The file must already be in this account's outbox folder (Javis's inbox channel copies it there); other paths are refused. Same rules as whatsapp_send_message.",
    inputSchema: {
      type: "object",
      properties: {
        chat_id: { type: "string" },
        path: { type: "string", description: "a file inside the outbox folder, 16 MB at most" },
        caption: { type: "string", description: "optional text under the image or file" },
        first_contact: { type: "boolean" },
      },
      required: ["chat_id", "path"],
    },
    annotations: { readOnlyHint: false, destructiveHint: true, openWorldHint: true },
    run: async (s, a) => {
      const file = outboxFile(s, a.path);
      const caption = String(a.caption || "").slice(0, 1000) || undefined;
      const ext = path.extname(file).toLowerCase();
      const image = [".jpg", ".jpeg", ".png", ".webp"].includes(ext);
      const content = () => (image
        ? { image: { url: file }, caption }
        : { document: { url: file }, fileName: path.basename(file), mimetype: MIME[ext] || "application/octet-stream", caption });
      return guardedSend(s, a, content, (caption || "").length);
    },
  },
  {
    name: "whatsapp_get_updates",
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
        const chat = s.store.chats[ev.chat] || {};
        out.push({
          seq: ev.seq, ...msgView(s, ev.chat, r), chat_name: s.store.nameOf(ev.chat), is_group: !!chat.is_group,
          phone: phoneOf(ev.chat) || undefined, from_me: r.from_me, by_javis: !!r.by_javis,
          sender_name: r.from_me ? undefined : s.store.nameOf(r.sender), media: r.media || undefined,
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
        serverInfo: { name: "javis-whatsapp", version: VERSION },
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
  process.stderr.write(`javis-whatsapp ${VERSION} mcp\n`);
  session.start();
}

export { TOOLS };
