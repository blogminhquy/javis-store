// The local copy of chats and recent messages. WeChat Web hands over no history: what this folder saw since the
// sign-in (live messages only) is all the tools can read.
//
// Chat ids. WeChat Web names every contact with an id that only lasts for one sign-in ("@3f9a..."), so a chat id
// built from it would change at every re-scan and the inbox would lose its threads. The id used here is derived from
// what stays the same: the name the owner gave the contact (remark), or else nickname + sex + region. Two contacts
// that look identical cannot be told apart that way, so both get an id that lasts only for the current sign-in:
// their history starts over after a re-scan, but a reply can never reach the wrong one of the two.
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { readJson, writeJson } from "./paths.mjs";
import { describe, plain, splitGroupContent } from "./text.mjs";

export const MAX_PER_CHAT = 300;
export const MAX_EVENTS = 500;   // live events kept for the inbox channel (`wechat_get_updates`)

const hash = (s, n = 16) => crypto.createHash("sha1").update(String(s)).digest("hex").slice(0, n);
const clean = (s) => plain(s).replace(/\s+/g, " ").trim();

// Literal ids WeChat itself uses for built-in chats. Only these two are kept: File Transfer, and friend requests.
const KEEP_LITERAL = new Set(["filehelper", "fmessage"]);

export const isGroupId = (id) => String(id || "").startsWith("room_");
export const isPersonId = (id) => String(id || "").startsWith("wx_");

// The lasting key of a contact, or null when it has nothing lasting to build one from.
export function keyOf(c) {
  const u = String((c && c.UserName) || "");
  if (u.startsWith("@@")) {
    const n = clean(c.NickName);
    return n ? "room_" + hash("room|" + n) : null;
  }
  const remark = clean(c.RemarkName);
  if (remark) return "wx_" + hash("remark|" + remark);
  const nick = clean(c.NickName);
  if (!nick) return null;
  return "wx_" + hash(["nick", nick, Number(c.Sex) || 0, clean(c.Province), clean(c.City)].join("|"));
}

export class Store {
  constructor(dir) {
    this.dir = dir;
    this.msgDir = path.join(dir, "messages");
    fs.mkdirSync(this.msgDir, { recursive: true, mode: 0o700 });
    this.chats = readJson(path.join(dir, "chats.json"), {});
    const meta = readJson(path.join(dir, "meta.json"), {});
    // Live events numbered in order, so a reader (the inbox channel) can ask "what came after N" and never miss or
    // repeat a message across restarts. Only the last MAX_EVENTS are kept.
    this.seq = Number(meta.seq) || 0;
    this.events = Array.isArray(meta.events) ? meta.events.slice(-MAX_EVENTS) : [];
    this.ambiguous = new Set(Array.isArray(meta.ambiguous) ? meta.ambiguous : []);
    // Known only for the current sign-in, never saved: WeChat's per-session contact ids.
    this.me = "";
    this.users = new Map();    // UserName -> contact
    this.idOf = new Map();     // UserName -> chat id
    this.userOf = new Map();   // chat id -> UserName
    this.pending = [];         // messages this tool is sending right now, to recognise their echo
    this.msgs = new Map();
    this.dirty = new Set();
    this.meta = false;
    this.timer = null;
  }

  // A new sign-in: every per-session id is void.
  beginSession(me) {
    if (this.me && this.me !== me) {
      this.users.clear();
      this.idOf.clear();
      this.userOf.clear();
    }
    this.me = me;
  }

  // ---- contacts ------------------------------------------------------------------------------------------------

  upsertContacts(list) {
    for (const c of list || []) {
      if (!c || !c.UserName) continue;
      const cur = this.users.get(c.UserName) || { UserName: c.UserName };
      for (const k of ["NickName", "RemarkName", "Sex", "Province", "City", "VerifyFlag", "MemberCount"]) {
        if (c[k] !== undefined && c[k] !== "" && c[k] !== null) cur[k] = c[k];
      }
      if (Array.isArray(c.MemberList) && c.MemberList.length) {
        cur.members = Object.fromEntries(c.MemberList.filter((m) => m && m.UserName)
          .map((m) => [m.UserName, clean(m.DisplayName) || clean(m.NickName)]));
      }
      this.users.set(c.UserName, cur);
      const id = this.idOf.get(c.UserName);
      if (id && this.chats[id]) {
        const name = this.display(cur);
        if (name && this.chats[id].name !== name) {
          this.chats[id].name = name;
          this.touchMeta();
        }
      }
    }
  }

  // Called once the whole address book is in: contacts that look identical are marked, then everyone gets an id.
  assignAll() {
    const seen = new Map();
    for (const c of this.users.values()) {
      const k = keyOf(c);
      if (k) seen.set(k, (seen.get(k) || 0) + 1);
    }
    const twins = [...seen].filter(([, n]) => n > 1).map(([k]) => k).sort();
    if (twins.join() !== [...this.ambiguous].sort().join()) {
      this.ambiguous = new Set(twins);
      this.touchMeta();
    }
    for (const u of this.users.keys()) this.idFor(u);
  }

  idFor(userName) {
    const u = String(userName || "");
    if (this.idOf.has(u)) return this.idOf.get(u);
    let id;
    if (!u.startsWith("@")) id = u;
    else {
      const c = this.users.get(u);
      const k = c ? keyOf(c) : null;
      const taken = k && this.userOf.has(k) && this.userOf.get(k) !== u;
      if (taken && !this.ambiguous.has(k)) {
        this.ambiguous.add(k);
        this.touchMeta();
      }
      id = !k || taken || this.ambiguous.has(k) ? (u.startsWith("@@") ? "room_tmp_" : "wx_tmp_") + hash(u, 12) : k;
    }
    this.idOf.set(u, id);
    this.userOf.set(id, u);
    return id;
  }

  // The per-session id to send to, or "" when this chat is not part of the current sign-in.
  userFor(id) {
    return this.userOf.get(String(id || "")) || "";
  }

  display(c) {
    if (!c) return "";
    const name = clean(c.RemarkName) || clean(c.NickName);
    if (name || !c.members) return name;
    return Object.values(c.members).filter(Boolean).slice(0, 3).join(", ");
  }

  nameOf(id) {
    if (id === "filehelper") return "File Transfer";
    if (id === "fmessage") return "Friend requests";
    const live = this.display(this.users.get(this.userOf.get(id)));
    return live || (this.chats[id] && this.chats[id].name) || id;
  }

  memberName(room, member) {
    const r = this.users.get(room);
    return (r && r.members && r.members[member]) || this.display(this.users.get(member)) || "";
  }

  // Chats this tool never keeps: official accounts and WeChat's own service chats.
  skipUser(u) {
    if (!u || u === this.me) return true;
    if (!u.startsWith("@")) return !KEEP_LITERAL.has(u);
    const c = this.users.get(u);
    return !!(c && (Number(c.VerifyFlag) & 8));
  }

  // ---- messages ------------------------------------------------------------------------------------------------

  messages(id) {
    if (!this.msgs.has(id)) {
      const list = readJson(this.fileOf(id), []);
      this.msgs.set(id, Array.isArray(list) ? list : []);
    }
    return this.msgs.get(id);
  }

  fileOf(id) {
    return path.join(this.msgDir, hash(id, 24) + ".json");
  }

  // This tool is about to send `text` (or a file of `type`) to `user`: if WeChat echoes it back before the send call
  // returns, the echo is Javis's own message, not the owner typing on the phone.
  expectEcho(user, type, text) {
    const now = Date.now();
    this.pending = this.pending.filter((p) => p.until > now);
    const p = { user, type, text: String(text || ""), until: now + 30000 };
    this.pending.push(p);
    return () => {
      this.pending = this.pending.filter((x) => x !== p);
    };
  }

  takePending(user, d) {
    const now = Date.now();
    const i = this.pending.findIndex((p) => p.until > now && p.user === user && p.type === d.type && (d.type !== "text" || p.text === d.text));
    if (i < 0) return false;
    this.pending.splice(i, 1);
    return true;
  }

  // One message from WeChat's sync (someone wrote, or the owner wrote on the phone). Returns {chat, rec, media} for a
  // newly stored message (`media` set when there is something to download), else null.
  add(m) {
    if (!m || !m.MsgId) return null;
    const fromMe = m.FromUserName === this.me;
    const peer = fromMe ? m.ToUserName : m.FromUserName;
    if (this.skipUser(peer)) return null;
    const isGroup = String(peer).startsWith("@@");
    let content = m.Content;
    let sender = "";
    if (isGroup && !fromMe) {
      const g = splitGroupContent(m.Content);
      content = g.content;
      sender = g.sender ? this.memberName(peer, g.sender) || "someone" : "someone";
    }
    const d = describe(m, content);
    if (!d) return null;
    const chat = this.idFor(peer);
    if (d.revoke) {
      const old = this.messages(chat).find((r) => r.id === String(d.revoke));
      if (old) {
        old.text = "[deleted]";
        delete old.media;
        this.markDirty(chat);
      }
      return null;
    }
    const byJavis = fromMe && this.takePending(peer, d);
    const rec = this.put(chat, {
      id: String(m.MsgId), ts: Number(m.CreateTime) || Math.floor(Date.now() / 1000), from_me: fromMe,
      sender: fromMe ? "me" : sender, type: d.type, text: d.text,
    }, byJavis);
    if (!rec) return null;
    const wantMedia = d.media && !fromMe && !isGroup;
    return { chat, rec, media: wantMedia ? { ...d.media, msg_id: rec.id, from: peer } : null };
  }

  // A message this tool sent, stored the moment WeChat accepted it.
  addSent(user, id, type, text) {
    const chat = this.idFor(user);
    return this.put(chat, { id: String(id), ts: Math.floor(Date.now() / 1000), from_me: true, sender: "me", type, text: String(text || "") }, true);
  }

  put(chat, rec, byJavis) {
    const list = this.messages(chat);
    const dup = list.find((r) => r.id === rec.id);
    if (dup) {
      if (byJavis && !dup.by_javis) {
        dup.by_javis = true;
        this.markDirty(chat);
      }
      return null;
    }
    if (byJavis) rec.by_javis = true;
    let i = list.length;
    while (i > 0 && list[i - 1].ts > rec.ts) i -= 1;
    list.splice(i, 0, rec);
    if (list.length > MAX_PER_CHAT) list.splice(0, list.length - MAX_PER_CHAT);
    const ch = this.chats[chat] || { id: chat, is_group: isGroupId(chat), last_ts: 0, last_text: "", unread: 0 };
    const name = this.nameOf(chat);
    if (name && name !== chat) ch.name = name;
    if (rec.ts >= ch.last_ts) {
      ch.last_ts = rec.ts;
      ch.last_text = rec.text.slice(0, 120);
      ch.last_from_me = rec.from_me;
    }
    if (rec.from_me) ch.unread = 0;   // the owner (or Javis) answered: the chat has been read
    else {
      ch.unread = (ch.unread || 0) + 1;
      ch.seen_incoming = true;
      ch.last_in_ts = Math.max(ch.last_in_ts || 0, rec.ts);
    }
    this.chats[chat] = ch;
    this.seq += 1;
    rec.seq = this.seq;
    this.events.push({ seq: this.seq, chat, id: rec.id });
    if (this.events.length > MAX_EVENTS) this.events.splice(0, this.events.length - MAX_EVENTS);
    this.dirty.add(chat);
    this.touchMeta();
    return rec;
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
        writeJson(path.join(this.dir, "meta.json"), { seq: this.seq, events: this.events, ambiguous: [...this.ambiguous] });
        this.meta = false;
      }
      for (const id of this.dirty) writeJson(this.fileOf(id), this.messages(id));
      this.dirty.clear();
    } catch (e) {
      process.stderr.write(`javis-wechat: could not save the local store: ${e.message}\n`);
    }
  }
}
