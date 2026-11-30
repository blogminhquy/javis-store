// Store, message text and the tools' brakes, with no WhatsApp connection: fake messages and a fake socket.
// Run after installing the locked tree:  npm ci --ignore-scripts && node test/tools.test.mjs
// (tests/javis.whatsapp/test_javis_whatsapp.py in the store does exactly that.)
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const dir = fs.mkdtempSync(path.join(os.tmpdir(), "javis-whatsapp-test-"));
process.env.JAVIS_WHATSAPP_DIR = dir;
process.env.JAVIS_WHATSAPP_MAX_PER_MINUTE = "2";
process.env.JAVIS_WHATSAPP_MAX_NEW_CHATS_PER_DAY = "1";
const { Store } = await import("../lib/store.mjs");
const { describe } = await import("../lib/text.mjs");
const { SendBudget } = await import("../lib/limits.mjs");
const { TOOLS } = await import("../lib/mcp.mjs");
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

// ---- sending: limits, first contact, typing ----
{
const st = new Store(path.join(dir, "store2"));
st.add({ key: { remoteJid: "84900000002@s.whatsapp.net", id: "A1", fromMe: false }, message: { conversation: "hi" }, messageTimestamp: now - 10 }, true);
const sent = []; const presence = [];
let n = 0;
const sock = {
  sendPresenceUpdate: async (p, j) => presence.push(p),
  sendMessage: async (jid, content, opts) => { sent.push({ jid, content, opts }); n++; return { key: { remoteJid: jid, id: "S" + n, fromMe: true }, message: { conversation: content.text }, messageTimestamp: Math.floor(Date.now() / 1000) }; },
  onWhatsApp: async (p) => [{ jid: p + "@s.whatsapp.net", exists: p !== "84911111111" }],
};
const s = { store: st, state: "open", budget: new SendBudget(path.join(dir, "store2")), sent: new Map(), ready: async () => sock };
const send = (a) => TOOLS.find((x) => x.name === "whatsapp_send_message").run(s, a).then((r) => r, (e) => ({ error: e.message }));
let r = await send({ chat_id: "84900000002", text: "chao ban", reply_to_id: "A1" });
check("reply to a known chat goes out", r.ok && sent.length === 1 && sent[0].opts && sent[0].opts.quoted, r);
check("typing shown first", presence[0] === "composing" && presence[1] === "paused", presence);
check("sent message stored as mine", st.messages("84900000002@s.whatsapp.net").at(-1).from_me === true);
r = await send({ chat_id: "84900000009", text: "hello" });
check("new person without first_contact refused", /never written/.test(r.error || ""), r);
r = await send({ chat_id: "84900000009", text: "hello", first_contact: true });
check("new person with first_contact goes out", r.ok, r);
r = await send({ chat_id: "84900000002", text: "again" });
check("per-minute limit stops the third message", /per minute/.test(r.error || ""), r);
s.budget.state.recent = [];
r = await send({ chat_id: "84900000008", text: "x", first_contact: true });
check("new-chats-per-day limit", /new chats per day/.test(r.error || ""), r);
r = await send({ chat_id: "1203630@g.us", text: "x" });
check("unknown group refused", /not known/.test(r.error || ""), r);
r = await send({ chat_id: "84900000002", text: "" });
check("empty text refused", /empty/.test(r.error || ""), r);
}

fs.rmSync(dir, { recursive: true, force: true });
console.log(fails ? `${fails} failed` : "all passed");
process.exit(fails ? 1 : 0);
