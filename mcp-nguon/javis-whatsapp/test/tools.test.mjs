// Store, message text and the tools' brakes, with no WhatsApp connection: fake messages and a fake socket.
// Run after installing the locked tree:  npm ci --ignore-scripts && node test/tools.test.mjs
// (tests/javis.whatsapp/test_javis_whatsapp.py in the store does exactly that.)
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const dir = fs.mkdtempSync(path.join(os.tmpdir(), "javis-whatsapp-test-"));
process.env.JAVIS_WHATSAPP_DIR = dir;
for (const k of ["MAX_PER_MINUTE", "MAX_REPLIES_PER_MINUTE", "MAX_PER_DAY", "MAX_NEW_CHATS_PER_DAY"]) delete process.env["JAVIS_WHATSAPP_" + k];
const { Store } = await import("../lib/store.mjs");
const { describe } = await import("../lib/text.mjs");
const { LIMITS, SendBudget } = await import("../lib/limits.mjs");
const { TOOLS } = await import("../lib/mcp.mjs");
// The same module again, loaded after the owner set caps through the environment (a second instance: the query
// string makes it a different module), to check the opt-in caps still work.
process.env.JAVIS_WHATSAPP_MAX_PER_MINUTE = "2";
process.env.JAVIS_WHATSAPP_MAX_NEW_CHATS_PER_DAY = "1";
process.env.JAVIS_WHATSAPP_MAX_REPLIES_PER_MINUTE = "3";
process.env.JAVIS_WHATSAPP_MAX_PER_DAY = "0";
const capped = await import("../lib/limits.mjs?caps");
let fails = 0;
const check = (n, c, x) => {
  console.log((c ? "ok   " : "FAIL ") + n + (c ? "" : "  " + JSON.stringify(x)));
  if (!c) fails += 1;
};
const now = Math.floor(Date.now() / 1000);

// ---- store and text ----
{
const st = new Store(path.join(dir, "store"));
// history: a chat known under its LID, with the phone number as alt
st.addLidMappings([{ lid: "123456@lid", pn: "84900000002@s.whatsapp.net" }]);
st.add({ key: { remoteJid: "123456@lid", id: "A1", fromMe: false }, message: { conversation: "xin chao" }, messageTimestamp: now - 100, pushName: "Lan" }, false);
check("LID chat stored under the phone number", !!st.chats["84900000002@s.whatsapp.net"], Object.keys(st.chats));
check("history message is not unread", st.chats["84900000002@s.whatsapp.net"].unread === 0);
check("pushName becomes the contact name", st.nameOf("84900000002@s.whatsapp.net") === "Lan", st.nameOf("84900000002@s.whatsapp.net"));
st.add({ key: { remoteJid: "84900000002@s.whatsapp.net", id: "A2", fromMe: false }, message: { imageMessage: { caption: "ao do" } }, messageTimestamp: now - 50 }, true);
check("live incoming counts unread", st.chats["84900000002@s.whatsapp.net"].unread === 1);
check("image described with caption", st.messages("84900000002@s.whatsapp.net").at(-1).text === "[image] ao do");
st.add({ key: { remoteJid: "84900000002@s.whatsapp.net", id: "A1x", fromMe: false }, message: { protocolMessage: { type: 14, key: { id: "A1" }, editedMessage: { conversation: "xin chao ban" } } }, messageTimestamp: now - 40 }, true);
check("edit replaces text", st.messages("84900000002@s.whatsapp.net")[0].text === "xin chao ban" && st.messages("84900000002@s.whatsapp.net").length === 2);
st.add({ key: { remoteJid: "84900000002@s.whatsapp.net", id: "A3", fromMe: true }, message: { extendedTextMessage: { text: "chao Lan" } }, messageTimestamp: now - 30 }, true);
check("owner reply from phone clears unread", st.chats["84900000002@s.whatsapp.net"].unread === 0);
st.add({ key: { remoteJid: "84900000002@s.whatsapp.net", id: "A3", fromMe: true }, message: { conversation: "dup" }, messageTimestamp: now - 30 }, true);
check("duplicate id ignored", st.messages("84900000002@s.whatsapp.net").length === 3);
st.add({ key: { remoteJid: "status@broadcast", id: "S1", fromMe: false }, message: { conversation: "status" } }, true);
check("status updates skipped", !st.chats["status@broadcast"]);
st.add({ key: { remoteJid: "1203630@g.us", id: "G1", fromMe: false, participant: "999@lid", participantAlt: "84900000003@s.whatsapp.net" }, message: { conversation: "hello group" }, messageTimestamp: now - 20, pushName: "Minh" }, true);
st.setGroupNames({ "1203630@g.us": { subject: "Nhom ban hang" } });
check("group sender resolved to phone", st.messages("1203630@g.us")[0].sender === "84900000003@s.whatsapp.net");
check("reaction ignored", describe({ reactionMessage: { text: "x" } }) === null);
check("ephemeral wrapper unwrapped", describe({ ephemeralMessage: { message: { conversation: "hi" } } }).text === "hi");
check("voice note duration", describe({ audioMessage: { ptt: true, seconds: 75 } }).text === "[voice message 1:15]");
st.flush();
const st2 = new Store(path.join(dir, "store"));
check("store survives a restart", st2.messages("84900000002@s.whatsapp.net").length === 3 && st2.chats["1203630@g.us"].name === "Nhom ban hang");
// tools over a fake session (no socket)
const s = { store: st2, state: "open", budget: { fresh: () => ({ sent: 0 }) }, me: null };
const t = (n) => TOOLS.find((x) => x.name === n);
const lc = await t("whatsapp_list_chats").run(s, {});
check("list_chats newest first", lc.chats[0].chat_id === "1203630@g.us" && lc.chats.length === 2, lc);
const sc = await t("whatsapp_search_chats").run(s, { query: "lan" });
check("search by name", sc.matches.length === 1 && sc.matches[0].phone === "84900000002", sc);
const sd = await t("whatsapp_search_chats").run(s, { query: "0000 0002" });
check("search by phone digits", sd.matches.some((m) => m.phone === "84900000002"), sd);
const gm = await t("whatsapp_get_messages").run(s, { chat_id: "+84 900 000 002", limit: 2 });
check("get_messages by phone, last 2, oldest first", gm.messages.length === 2 && gm.messages[1].text === "chao Lan" && gm.more_before === true, gm);
const nm = await t("whatsapp_get_new_messages").run(s, { since_minutes: 5 });
check("new messages exclude mine", nm.messages.every((m) => m.from !== "me") && nm.messages.length === 3, nm);
}

// ---- no sending cap by default ----
{
check("no cap by default", LIMITS.perMinute === 0 && LIMITS.perMinuteReply === 0 && LIMITS.perDay === 0 && LIMITS.newPerDay === 0, LIMITS);
check("pacing stays: 3 seconds between two messages", LIMITS.minGapMs === 3000, LIMITS);
const b = new SendBudget(path.join(dir, "store-free"));
for (let i = 0; i < 1000; i++) b.record(i % 2 === 0);
check("1000 messages in a minute, 500 of them to new people, and the next still may go",
  b.check(false, false) === null && b.check(true, false) === null && b.check(false, true) === null, b.state);
check("the gap between two messages still applies", b.waitMs() > 0, b.waitMs());
const st = await TOOLS.find((x) => x.name === "whatsapp_status").run({ store: new Store(path.join(dir, "store-free")), state: "open", budget: b, me: null }, {});
check("status reports no cap", st.limits.per_minute === null && st.limits.per_day === null && st.limits.new_chats_per_day === null
  && st.limits.replies_per_minute === null && st.limits.min_gap_seconds === 3 && st.sent_today === 1000, st);
check("an env cap of 0 means no cap, not 'nothing may go'", capped.LIMITS.perDay === 0, capped.LIMITS);
}

// ---- sending: opt-in caps, first contact, typing, Javis's own ids ----
{
const st = new Store(path.join(dir, "store2"));
st.add({ key: { remoteJid: "84900000002@s.whatsapp.net", id: "A1", fromMe: false }, message: { conversation: "hi" }, messageTimestamp: now - 10 }, true);
const sent = []; const presence = [];
const sock = {
  user: { id: "84999999999:3@s.whatsapp.net" },
  sendPresenceUpdate: async (p, j) => presence.push(p),
  sendMessage: async (jid, content, opts) => {
    sent.push({ jid, content, opts });
    return { key: { remoteJid: jid, id: opts.messageId, fromMe: true }, message: { conversation: content.text || content.caption || "" }, messageTimestamp: Math.floor(Date.now() / 1000) };
  },
  onWhatsApp: async (p) => [{ jid: p + "@s.whatsapp.net", exists: p !== "84911111111" }],
};
const outbox = path.join(dir, "outbox2");
fs.mkdirSync(outbox, { recursive: true });
const s = { store: st, state: "open", budget: new capped.SendBudget(path.join(dir, "store2")), sent: new Map(), ready: async () => sock, d: { outbox } };
const tool = (name) => (a) => TOOLS.find((x) => x.name === name).run(s, a).then((r) => r, (e) => ({ error: e.message }));
const send = tool("whatsapp_send_message");
const sendFile = tool("whatsapp_send_file");
let r = await send({ chat_id: "84900000002", text: "chao ban", reply_to_id: "A1" });
check("reply to a known chat goes out", r.ok && sent.length === 1 && sent[0].opts && sent[0].opts.quoted, r);
check("typing shown first", presence[0] === "composing" && presence[1] === "paused", presence);
const mine = st.messages("84900000002@s.whatsapp.net").at(-1);
check("sent message stored as mine and as Javis's", mine.from_me === true && mine.by_javis === true && sent[0].opts.messageId === mine.id, mine);
st.add({ key: { remoteJid: "84900000002@s.whatsapp.net", id: mine.id, fromMe: true }, message: { conversation: "chao ban" } }, "append");
check("WhatsApp's echo of it is not a second message", st.messages("84900000002@s.whatsapp.net").filter((m) => m.id === mine.id).length === 1);
r = await send({ chat_id: "84900000009", text: "hello" });
check("new person without first_contact refused", /never written/.test(r.error || ""), r);
r = await send({ chat_id: "84900000009", text: "hello", first_contact: true });
check("new person with first_contact goes out", r.ok, r);
r = await send({ chat_id: "84900000009", text: "again", first_contact: true });
check("an opt-in per-minute cap (2 here) stops a third message that is not a reply", /2 messages per minute/.test(r.error || ""), r);
r = await send({ chat_id: "84900000002", text: "reply" });
check("a reply to someone who just wrote gets the higher allowance (3 here)", r.ok, r);
r = await send({ chat_id: "84900000002", text: "reply again" });
check("and that allowance has its own limit", /for replies/.test(r.error || ""), r);
s.budget.state.recent = [];
r = await send({ chat_id: "84900000008", text: "x", first_contact: true });
check("an opt-in new-chats-per-day cap (1 here)", /new chats per day/.test(r.error || ""), r);
s.budget = new SendBudget(path.join(dir, "store2-free"));
r = await send({ chat_id: "84900000008", text: "x", first_contact: true });
check("without caps the same message goes out", r.ok, r);
r = await send({ chat_id: "1203630@g.us", text: "x" });
check("unknown group refused", /not known/.test(r.error || ""), r);
r = await send({ chat_id: "84900000002", text: "" });
check("empty text refused", /empty/.test(r.error || ""), r);
s.budget.state.recent = [];
const outside = path.join(dir, "secret.txt");
fs.writeFileSync(outside, "key");
r = await sendFile({ chat_id: "84900000002", path: outside });
check("a file outside the outbox is refused", /outbox/.test(r.error || ""), r);
r = await sendFile({ chat_id: "84900000002", path: "../secret.txt" });
check("a relative path climbing out of the outbox is refused", /outbox/.test(r.error || ""), r);
fs.writeFileSync(path.join(outbox, "ao.jpg"), "jpg");
fs.writeFileSync(path.join(outbox, "bang-gia.pdf"), "pdf");
r = await sendFile({ chat_id: "84900000002", path: path.join(outbox, "ao.jpg"), caption: "mau ao" });
check("an image in the outbox goes out as an image with its caption", r.ok && sent.at(-1).content.image && sent.at(-1).content.caption === "mau ao", r);
r = await sendFile({ chat_id: "84900000002", path: "bang-gia.pdf" });
check("a PDF goes out as a document with its name", r.ok && sent.at(-1).content.document && sent.at(-1).content.fileName === "bang-gia.pdf" && sent.at(-1).content.mimetype === "application/pdf", r);
}

// ---- the inbox feed: whatsapp_get_updates ----
{
const st = new Store(path.join(dir, "store3"));
const s = { store: st, state: "open" };
const upd = (a) => TOOLS.find((x) => x.name === "whatsapp_get_updates").run(s, a);
let r = await upd({});
check("first call: only a starting number, no events", r.latest_seq === 0 && r.events.length === 0, r);
st.add({ key: { remoteJid: "84900000005@s.whatsapp.net", id: "H1", fromMe: false }, message: { conversation: "old" }, messageTimestamp: now - 900 }, false);
check("history makes no event", st.seq === 0);
st.add({ key: { remoteJid: "84900000005@s.whatsapp.net", id: "N1", fromMe: false }, message: { conversation: "gia bao nhieu" }, messageTimestamp: now - 5, pushName: "Hoa" }, "notify");
st.add({ key: { remoteJid: "84900000005@s.whatsapp.net", id: "P1", fromMe: true }, message: { conversation: "de em xem" }, messageTimestamp: now - 4 }, "append");
st.add({ key: { remoteJid: "84900000005@s.whatsapp.net", id: "J1", fromMe: true }, message: { conversation: "da 150k a" }, messageTimestamp: now - 3 }, "sent");
r = await upd({ after_seq: 0 });
check("three live events in order", r.events.map((e) => e.id).join() === "N1,P1,J1" && r.latest_seq === 3, r);
check("customer, owner on the phone, and Javis are told apart",
  !r.events[0].from_me && r.events[0].sender_name === "Hoa" && r.events[1].from_me && !r.events[1].by_javis && r.events[2].by_javis, r.events);
r = await upd({ after_seq: 2 });
check("after_seq returns only what came after", r.events.length === 1 && r.events[0].seq === 3, r);
r = await upd({ after_seq: 99 });
check("a number from the future (a reset store) says reset", r.reset === true && r.events.length === 0, r);
const got = st.add({ key: { remoteJid: "84900000005@s.whatsapp.net", id: "M1", fromMe: false }, message: { imageMessage: { caption: "mau nay" } }, messageTimestamp: now - 1 }, "notify");
got.rec.media_pending = Date.now();
r = await upd({ after_seq: 3 });
check("an image still downloading is held back", r.events.length === 0, r);
got.rec.media_pending = Date.now() - 30000;
r = await upd({ after_seq: 3 });
check("but not for more than 20 seconds", r.events.length === 1 && r.events[0].text === "[image] mau nay", r);
delete got.rec.media_pending;
got.rec.media = "/tmp/x.jpg";
r = await upd({ after_seq: 3 });
check("the downloaded file travels with the event", r.events[0].media === "/tmp/x.jpg", r);
st.flush();
const again = new Store(path.join(dir, "store3"));
check("the numbering survives a restart", again.seq === 4 && again.events.length === 4, [again.seq, again.events.length]);
}

// ---- files in groups and albums: whatsapp_download_media ----
{
const G = "1203640@g.us";
const st = new Store(path.join(dir, "store4"));
const media = path.join(dir, "store4", "media");
const pic = (extra) => ({ mediaKey: Buffer.from("k".repeat(32)), directPath: "/v/t62/a", url: "https://mmg.whatsapp.net/v/t62/a", mimetype: "image/jpeg", fileLength: 9, ...extra });
const put = (id, message, more = {}) => st.add({ key: { remoteJid: G, id, fromMe: false, participant: "84900000003@s.whatsapp.net" }, message, messageTimestamp: now - 5, ...more }, "notify");
const inAlbum = (id, wrapped) => {
  const info = { messageAssociation: { associationType: 1, parentMessageKey: { remoteJid: G, id: "ALB" } } };
  return put(id, wrapped
    ? { associatedChildMessage: { message: { imageMessage: pic(), messageContextInfo: info } } }
    : { imageMessage: pic({ caption: "mat bang" }), messageContextInfo: info });
};
const asked = [];
let answer = async () => Buffer.from("jpegbytes");
const s = {
  store: st, state: "open", d: { media }, logger: console, ready: async () => ({ updateMediaMessage: async (m) => m }),
  getMedia: async (m, type, opts, ctx) => { asked.push(m); return answer(m, ctx); },
};
const tool = (name, a) => TOOLS.find((x) => x.name === name).run(s, a).then((r) => r, (e) => ({ error: e.message }));
const down = (message_id) => tool("whatsapp_download_media", { chat_id: G, message_id });
put("ALB", { albumMessage: { expectedImageCount: 2 } });
let r = await down("ALB");
check("an album whose pictures are still on the way says so", /not arrived yet/.test(r.error || ""), r);
inAlbum("P1", false);
inAlbum("P2", true);
put("DOC", { documentWithCaptionMessage: { message: { documentMessage: pic({ fileName: "bao-gia.xlsx", mimetype: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", caption: "xem file" }) } } });
put("TXT", { conversation: "chao" });
put("BIG", { documentMessage: pic({ fileName: "phim.zip", mimetype: "application/zip", fileLength: 900 * 1024 * 1024 }) });
const view = (await tool("whatsapp_get_messages", { chat_id: G })).messages;
const seen = (id) => view.find((m) => m.id === id);
check("an album names its pictures and each picture names its album",
  seen("ALB").text === "[album: 2 images]" && seen("ALB").album_items.join() === "P1,P2" && seen("P1").album_id === "ALB" && seen("P2").album_id === "ALB", view);
check("a file shows its name and size, never its key or address", seen("DOC").file.name === "bao-gia.xlsx" && seen("DOC").file.size === 9
  && !JSON.stringify(view).includes("mmg.whatsapp") && !JSON.stringify(view).includes(Buffer.from("k".repeat(32)).toString("base64")), seen("DOC"));
r = await down("ALB");
check("an album downloads every picture", r.files.length === 2 && r.files.every((f) => f.path.startsWith(media) && fs.readFileSync(f.path, "utf8") === "jpegbytes"), r);
check("the caption comes along", r.files[0].text === "[image] mat bang", r.files);
check("the download is asked with the stored key", Buffer.from(asked[0].message.imageMessage.mediaKey).toString() === "k".repeat(32) && asked[0].key.remoteJid === G, asked[0]);
r = await down("P1");
check("a file already on disk is not downloaded again", r.files.length === 1 && asked.length === 2, asked.length);
st.flush();
s.store = new Store(path.join(dir, "store4"));
r = await down("DOC");
check("a document downloads after a restart, with its own extension", r.files && r.files[0].path.endsWith(".xlsx") && r.files[0].file.name === "bao-gia.xlsx" && r.files[0].bytes === 9, r);
r = await down("TXT");
check("a text message has no file", /has no file/.test(r.error || ""), r);
r = await down("BIG");
check("a file over 50 MB is refused before downloading", /over 50 MB/.test(r.error || "") && asked.length === 3, r);
r = await down("NOPE");
check("an unknown message says so", /no such message/.test(r.error || ""), r);
// WhatsApp dropped the file: the phone uploads it again to a new place, which is kept
s.store.add({ key: { remoteJid: G, id: "OLD", fromMe: false, participant: "84900000003@s.whatsapp.net" }, message: { imageMessage: pic() }, messageTimestamp: now - 4 }, "notify");
answer = async (m, ctx) => {
  await ctx.reuploadRequest(m);
  m.message.imageMessage.directPath = "/v/t62/new";
  m.message.imageMessage.url = "https://mmg.whatsapp.net/v/t62/new";
  return Buffer.from("again");
};
r = await down("OLD");
check("a file WhatsApp dropped comes back through the phone, and its new place is kept",
  r.files && s.store.recordOf(G, "OLD").file.path === "/v/t62/new", r);
answer = async () => { throw new Error("Request failed with status code 410"); };
s.store.add({ key: { remoteJid: G, id: "GONE", fromMe: false, participant: "84900000003@s.whatsapp.net" }, message: { imageMessage: pic() }, messageTimestamp: now - 3 }, "notify");
r = await down("GONE");
check("a file nobody has any more says what to do", /keep the phone online/.test(r.error || ""), r);
s.store.add({ key: { remoteJid: G, id: "RV", fromMe: false, participant: "84900000003@s.whatsapp.net" }, message: { protocolMessage: { type: 0, key: { id: "GONE" } } } }, "notify");
r = await down("GONE");
check("a message its sender deleted is not downloaded", /deleted this message/.test(r.error || "") && !s.store.recordOf(G, "GONE").file, r);
s.store.messages(G).push({ id: "V0", ts: now, from_me: false, sender: "x", type: "image", text: "[image]", key: { remoteJid: G, id: "V0" } });
r = await down("V0");
check("a message from before this version says to send it again", /send it again/.test(r.error || ""), r);
}

fs.rmSync(dir, { recursive: true, force: true });
console.log(fails ? `${fails} failed` : "all passed");
process.exit(fails ? 1 : 0);
