// The local copy of chats, contacts and recent messages. WhatsApp keeps no server-side history for a linked device:
// what this folder saw (history sync at sign-in, then live messages) is all the tools can read.
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { isJidGroup, isLidUser, isPnUser, jidNormalizedUser } from "@whiskeysockets/baileys";
import { readJson, writeJson } from "./paths.mjs";
import { fileRefOf } from "./media.mjs";
import { albumOf, describe } from "./text.mjs";

export const MAX_PER_CHAT = 300;
export const MAX_EVENTS = 500;   // live events kept for the inbox channel (`whatsapp_get_updates`)

// How a message reached the store: "history" (sync at sign-in), "notify" (just arrived), "append" (the owner's own
// message typed on the phone, or another live copy), "sent" (sent by this tool, i.e. by Javis).
const LIVE = new Set(["notify", "append", "sent"]);

export const phoneOf = (jid) => (isPnUser(jid) ? String(jid).split("@")[0].split(":")[0] : "");

// Chats this tool never touches: status updates, broadcast lists, channels.
export const skipJid = (jid) => !jid || jid === "status@broadcast" || /@(broadcast|newsletter)$/.test(jid);

const toSeconds = (v) => {
  if (v === null || v === undefined) return 0;
  if (typeof v === "number") return v;
  if (typeof v === "object" && typeof v.toNumber === "function") return v.toNumber();
  return Number(v) || 0;
};

export class Store {
  constructor(dir) {
    this.dir = dir;
    this.msgDir = path.join(dir, "messages");
    fs.mkdirSync(this.msgDir, { recursive: true, mode: 0o700 });
    this.chats = readJson(path.join(dir, "chats.json"), {});
    const c = readJson(path.join(dir, "contacts.json"), {});
    this.contacts = c.contacts || {};
    this.lidToPn = c.lid_to_pn || {};
    // Live events numbered in order, so a reader (the inbox channel) can ask "what came after N" and never miss or
    // repeat a message across restarts. Only the last MAX_EVENTS are kept.
    this.seq = Number(c.seq) || 0;
    this.events = Array.isArray(c.events) ? c.events.slice(-MAX_EVENTS) : [];
    // ids of messages Javis itself sent, known before WhatsApp echoes them back
    this.javisIds = new Set();
    this.msgs = new Map();
    this.dirty = new Set();
    this.meta = false;
    this.timer = null;
  }

  // A private chat can arrive under its phone-number id or its LID (WhatsApp's hidden id). One chat, one id: the
  // phone-number form whenever it is known, so "message 8490..." finds the chat the history put under a LID.
  canonical(jid, alt) {
    if (!jid) return "";
    if (isJidGroup(jid)) return jid;
    let id = jidNormalizedUser(jid);
    if (isLidUser(id)) {
      if (alt && isPnUser(alt)) {
        const pn = jidNormalizedUser(alt);
        if (this.lidToPn[id] !== pn) {
          this.lidToPn[id] = pn;
          this.touchMeta();
        }
        return pn;
      }
      if (this.lidToPn[id]) return this.lidToPn[id];
    }
    return id;
  }

  addLidMappings(list) {
    for (const m of list || []) {
      if (m && m.lid && m.pn) {
        this.lidToPn[jidNormalizedUser(m.lid)] = jidNormalizedUser(m.pn);
        this.touchMeta();
      }
    }
  }

  nameOf(jid) {
    const chat = this.chats[jid];
    const ct = this.contacts[jid] || {};
    return chat?.name || ct.name || ct.notify || ct.verifiedName || phoneOf(jid) || jid;
  }

  upsertContacts(list) {
    for (const ct of list || []) {
      if (!ct || !ct.id) continue;
      const id = this.canonical(ct.id, ct.phoneNumber);
      if (skipJid(id)) continue;
      const cur = this.contacts[id] || {};
      const next = { ...cur };
      for (const k of ["name", "notify", "verifiedName"]) if (ct[k]) next[k] = String(ct[k]);
      this.contacts[id] = next;
    }
    this.touchMeta();
  }

  upsertChats(list) {
    for (const ch of list || []) {
      if (!ch || !ch.id) continue;
      const id = this.canonical(ch.id, ch.pnJid);
      if (skipJid(id)) continue;
      const cur = this.chats[id] || { id, is_group: !!isJidGroup(id), last_ts: 0, last_text: "", unread: 0 };
      if (ch.name || ch.subject) cur.name = String(ch.name || ch.subject);
      if (typeof ch.unreadCount === "number") cur.unread = Math.max(0, ch.unreadCount);
      const ts = toSeconds(ch.conversationTimestamp);
      if (ts > cur.last_ts) cur.last_ts = ts;
      this.chats[id] = cur;
    }
    this.touchMeta();
  }

  setGroupNames(groups) {
    for (const [id, g] of Object.entries(groups || {})) {
      if (!g || !g.subject) continue;
      const cur = this.chats[id] || { id, is_group: true, last_ts: 0, last_text: "", unread: 0 };
      cur.name = String(g.subject);
      this.chats[id] = cur;
    }
    this.touchMeta();
  }

  messages(jid) {
    if (!this.msgs.has(jid)) {
      const list = readJson(this.fileOf(jid), []);
      this.msgs.set(jid, Array.isArray(list) ? list : []);
    }
    return this.msgs.get(jid);
  }

  fileOf(jid) {
    return path.join(this.msgDir, crypto.createHash("sha1").update(jid).digest("hex").slice(0, 24) + ".json");
  }

  // Store one WAMessage that reached this device the way `mode` says (see LIVE above; `true`/`false` mean "notify" and
  // "history"). Returns {chat, rec} for a newly stored message, else null.
  add(wam, mode) {
    if (mode === true) mode = "notify";
    if (!mode) mode = "history";
    const live = mode === "notify";
    const key = wam && wam.key;
    if (!key || !key.remoteJid || !key.id) return null;
    const chat = this.canonical(key.remoteJid, key.remoteJidAlt);
    if (skipJid(chat)) return null;
    const d = describe(wam.message);
    if (!d) return null;
    const list = this.messages(chat);
    if (d.revoke || d.edit) {
      const old = list.find((r) => r.id === (d.revoke || d.edit));
      if (old) {
        old.text = d.revoke ? "[deleted]" : d.text;
        if (d.edit) old.edited = true;
        if (d.revoke) {
          old.deleted = true;
          delete old.file;   // taken back by its sender: not to be downloaded any more
        }
        this.dirty.add(chat);
        this.schedule();
      }
      return null;
    }
    const byJavis = mode === "sent" || this.javisIds.has(key.id);
    const dup = list.find((r) => r.id === key.id);
    if (dup) {
      if (byJavis && !dup.by_javis) {
        dup.by_javis = true;
        this.dirty.add(chat);
        this.schedule();
      }
      return null;
    }
    const isGroup = !!isJidGroup(chat);
    const sender = key.fromMe ? "me" : isGroup ? this.canonical(key.participant, key.participantAlt) : chat;
    if (wam.pushName && !key.fromMe && sender && sender !== "me") {
      const ct = this.contacts[sender] || {};
      if (ct.notify !== wam.pushName) {
        this.contacts[sender] = { ...ct, notify: String(wam.pushName) };
        this.touchMeta();
      }
    }
    const rec = {
      id: key.id,
      ts: toSeconds(wam.messageTimestamp) || Math.floor(Date.now() / 1000),
      from_me: !!key.fromMe,
      sender,
      type: d.type,
      text: d.text,
      // what readMessages and a quoted reply need, nothing more
      key: { remoteJid: key.remoteJid, id: key.id, fromMe: !!key.fromMe, participant: key.participant || undefined },
    };
    if (byJavis) rec.by_javis = true;
    const file = fileRefOf(wam.message);
    if (file) rec.file = file;
    const album = albumOf(wam.message);
    if (album) rec.album_id = album;
    const quoted = wam.message?.extendedTextMessage?.contextInfo?.stanzaId;
    if (quoted) rec.reply_to = quoted;
    let i = list.length;
    while (i > 0 && list[i - 1].ts > rec.ts) i -= 1;
    list.splice(i, 0, rec);
    if (list.length > MAX_PER_CHAT) list.splice(0, list.length - MAX_PER_CHAT);
    const ch = this.chats[chat] || { id: chat, is_group: isGroup, last_ts: 0, last_text: "", unread: 0 };
    if (rec.ts >= ch.last_ts) {
      ch.last_ts = rec.ts;
      ch.last_text = rec.text.slice(0, 120);
      ch.last_from_me = rec.from_me;
    }
    if (live && !rec.from_me) ch.unread = (ch.unread || 0) + 1;
    if (rec.from_me && live) ch.unread = 0;   // the owner answered from the phone: the chat has been read
    ch.seen_incoming = ch.seen_incoming || !rec.from_me;
    if (!rec.from_me) ch.last_in_ts = Math.max(ch.last_in_ts || 0, rec.ts);
    this.chats[chat] = ch;
    if (LIVE.has(mode)) {
      this.seq += 1;
      rec.seq = this.seq;
      this.events.push({ seq: this.seq, chat, id: rec.id });
      if (this.events.length > MAX_EVENTS) this.events.splice(0, this.events.length - MAX_EVENTS);
    }
    this.dirty.add(chat);
    this.touchMeta();
    return { chat, rec };
  }

  // The record an event points at, or null when it fell out of the chat's last MAX_PER_CHAT messages.
  recordOf(chat, id) {
    return this.messages(chat).find((r) => r.id === id) || null;
  }

  markDirty(chat) {
    this.dirty.add(chat);
    this.schedule();
  }

  touchMeta() {
    this.meta = true;
    this.schedule();
  }

  schedule() {
    if (this.timer) return;
    this.timer = setTimeout(() => {
      this.timer = null;
      this.flush();
    }, 1500);
    if (this.timer.unref) this.timer.unref();
  }

  flush() {
    if (this.timer) {
      clearTimeout(this.timer);
      this.timer = null;
    }
    try {
      if (this.meta) {
        writeJson(path.join(this.dir, "chats.json"), this.chats);
        writeJson(path.join(this.dir, "contacts.json"), {
          contacts: this.contacts, lid_to_pn: this.lidToPn, seq: this.seq, events: this.events,
        });
        this.meta = false;
      }
      for (const jid of this.dirty) writeJson(this.fileOf(jid), this.messages(jid));
      this.dirty.clear();
    } catch (e) {
      process.stderr.write(`javis-whatsapp: could not save the local store: ${e.message}\n`);
    }
  }
}
