// javis-wechat against a stand-in for WeChat's web hosts (test/fake-wechat.mjs): no WeChat account, no network.
//   node test/tools.test.mjs
// (tests/javis.wechat/test_javis_wechat.py in the store runs exactly this.)
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { startFake } from "./fake-wechat.mjs";

const dir = fs.mkdtempSync(path.join(os.tmpdir(), "javis-wechat-test-"));
process.env.JAVIS_WECHAT_DIR = dir;
process.env.JAVIS_WECHAT_MAX_PER_MINUTE = "3";
process.env.JAVIS_WECHAT_MAX_REPLIES_PER_MINUTE = "4";
process.env.JAVIS_WECHAT_MAX_NEW_CHATS_PER_DAY = "1";
process.env.JAVIS_WECHAT_MIN_GAP_MS = "0";
process.env.JAVIS_WECHAT_PACE = "0";
const { describe, plain, splitGroupContent } = await import("../lib/text.mjs");
const { keyOf, Store } = await import("../lib/store.mjs");
const { WebClient, hostsFor, qrText } = await import("../lib/web.mjs");
const { signIn, NOT_CONFIRMED } = await import("../lib/signin.mjs");
const { dirs, writeJson } = await import("../lib/paths.mjs");
const { Session, TOOLS } = await import("../lib/mcp.mjs");

let fails = 0;
const check = (n, c, x) => {
  console.log((c ? "ok   " : "FAIL ") + n + (c ? "" : "  " + JSON.stringify(x)));
  if (!c) fails += 1;
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (cond, ms = 8000) => {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    if (await cond()) return true;
    await sleep(50);
  }
  return false;
};
const tool = (n) => TOOLS.find((x) => x.name === n);
const fails_with = async (p) => p.then(() => "", (e) => e.message || String(e));

// ---- message text -------------------------------------------------------------------------------------------------
check("emoji span becomes the character, breaks become new lines", plain("hi <span class=\"emoji emoji1f604\"></span><br/>a &lt;b&gt; &amp;") === "hi \u{1F604}\na <b> &");
check("text message", describe({ MsgType: 1, Content: "xin chào" }).text === "xin chào");
check("image is a label with something to download", describe({ MsgType: 3, Content: "&lt;msg&gt;..." }).media.kind === "image");
check("voice note length", describe({ MsgType: 34, VoiceLength: 75000 }).text === "[voice message 1:15]");
check("file carries its name and media id", JSON.stringify(describe({ MsgType: 49, AppMsgType: 6, FileName: "bao gia.pdf", MediaId: "@m1" }).media) === JSON.stringify({ kind: "file", media_id: "@m1", file_name: "bao gia.pdf" }));
check("a quoting reply reads as its text", describe({ MsgType: 49, AppMsgType: 57, Content: "&lt;msg&gt;&lt;appmsg&gt;&lt;title&gt;ok chị&lt;/title&gt;&lt;/appmsg&gt;&lt;/msg&gt;" }).text === "ok chị");
check("a recalled message names what it takes back", describe({ MsgType: 10002, Content: "&lt;sysmsg type=\"revokemsg\"&gt;&lt;revokemsg&gt;&lt;msgid&gt;1001&lt;/msgid&gt;&lt;/revokemsg&gt;&lt;/sysmsg&gt;" }).revoke === "1001");
check("status noise is dropped", describe({ MsgType: 51, Content: "" }) === null);
check("friend request", describe({ MsgType: 37, RecommendInfo: { NickName: "Hoa", Content: "cho em hỏi giá" } }).text === "[friend request from Hoa: cho em hỏi giá]");
check("group prefix split", JSON.stringify(splitGroupContent("@abc12:<br/>chào cả nhà")) === JSON.stringify({ sender: "@abc12", content: "chào cả nhà" }));

// ---- chat ids that outlive a sign-in ---------------------------------------------------------------------------------
{
  const mk = (gen) => {
    const st = new Store(path.join(dir, "ids"));
    st.beginSession("@me" + gen);
    st.upsertContacts([
      { UserName: "@lan" + gen, NickName: "Lan Nguyen", RemarkName: "Chị Lan", Sex: 2 },
      { UserName: "@la" + gen, NickName: "Linh", Sex: 2 }, { UserName: "@lb" + gen, NickName: "Linh", Sex: 2 },
      { UserName: "@@r" + gen, NickName: "Nhóm bán hàng" }, { UserName: "@@noname" + gen, NickName: "" },
    ]);
    st.assignAll();
    return st;
  };
  const a = mk(1);
  const b = mk(2);
  check("a contact keeps its chat id across sign-ins", a.idFor("@lan1") === b.idFor("@lan2") && a.idFor("@lan1").startsWith("wx_"), [a.idFor("@lan1"), b.idFor("@lan2")]);
  check("a named group keeps its id too", a.idFor("@@r1") === b.idFor("@@r2") && a.idFor("@@r1").startsWith("room_"));
  check("look-alike contacts get ids of this sign-in only", a.idFor("@la1").startsWith("wx_tmp_") && a.idFor("@la1") !== a.idFor("@lb1") && a.idFor("@la1") !== b.idFor("@la2"), [a.idFor("@la1"), a.idFor("@lb1")]);
  check("a group without a name has no lasting id", a.idFor("@@noname1").startsWith("room_tmp_"));
  check("the id leads back to this sign-in's contact", b.userFor(b.idFor("@lan2")) === "@lan2" && b.userFor(a.idFor("@la1")) === "");
  check("remark wins over nickname", keyOf({ UserName: "@x", NickName: "A", RemarkName: "Khách sỉ" }) === keyOf({ UserName: "@y", NickName: "B", RemarkName: "Khách sỉ" }));
  // someone who shows up later with the looks of a known contact must not take over that contact's id
  a.upsertContacts([{ UserName: "@lan_twin", NickName: "Whoever", RemarkName: "Chị Lan" }]);
  check("a late look-alike never takes a known contact's id", a.idFor("@lan_twin") !== a.idFor("@lan1") && a.userFor(a.idFor("@lan1")) === "@lan1");
}

// ---- the web protocol, against the stand-in ---------------------------------------------------------------------------
const fake = await startFake();
const opts = { mapUrl: fake.mapUrl };

check("only WeChat's own hosts", (await fails_with(new WebClient(opts).raw("https://example.com/x"))).includes("not a WeChat web host")
  && (await fails_with(new WebClient(opts).raw("http://wx.qq.com/x"))).includes("not a WeChat web host"));
check("an unknown account host is refused", (() => {
  try {
    hostsFor("wx.qq.com.evil.io");
    return false;
  } catch {
    return hostsFor("web2.wechat.com").push === "https://webpush.web2.wechat.com/cgi-bin/mmwebwx-bin";
  }
})());

{
  const c = new WebClient(opts);
  fake.logins = [408, 201, 200];
  const shown = [];
  let scanned = 0;
  await signIn(c, { onQr: (u) => shown.push(qrText(u)), onScanned: () => { scanned += 1; }, giveUpAt: Date.now() + 20000 });
  check("QR payload is WeChat's sign-in link", shown.length === 1 && shown[0] === "https://login.weixin.qq.com/l/uuid1==", shown);
  check("scan reported once", scanned === 1);
  check("sign-in sent the desktop client headers", fake.seen.uos === 1 && fake.seen.referer.includes("wx.qq.com"), fake.seen);
  check("session read from the answer and the cookies", c.s.host === "wx2.qq.com" && c.s.sid === "SID2" && c.s.uin === fake.uin && c.s.skey === "@crypt_skey2" && c.s.data_ticket === "DT2", c.s);
  check("pass ticket kept decoded", c.s.pass_ticket === "p+t/2", c.s.pass_ticket);
  await c.init();
  check("init sends the cookies and the ticket encoded once", fake.seen.cookie.includes("wxsid=SID2") && fake.seen.cookie.includes("webwx_data_ticket=DT2") && fake.seen.passTicket === "p+t/2" && fake.seen.initSid === "SID2", fake.seen);
  check("who I am", c.me === "@me2" && c.s.user.NickName.includes("Quy"));
  writeJson(dirs().session, c.s);
}
{
  fake.refuse = { ret: 1203, message: "For account security, this account cannot log in to Web WeChat." };
  fake.logins = [200];
  const why = await fails_with(signIn(new WebClient(opts), { onQr: () => {}, giveUpAt: Date.now() + 5000 }));
  check("a refused account says so in words", why.includes("refuses web sign-in") && why.includes("1203") && why.includes("cannot log in to Web WeChat"), why);
  fake.refuse = null;
  fake.logins = [666];
  const evil = await fails_with(signIn(new WebClient(opts), { onQr: () => {}, giveUpAt: Date.now() + 5000 }));
  check("a sign-in pointed at a foreign host is refused", evil.includes("unexpected web host"), evil);
  fake.logins = [400, 200];
  const shown = [];
  await signIn(new WebClient(opts), { onQr: (u) => shown.push(u), giveUpAt: Date.now() + 5000 });
  check("an expired QR is replaced by a new one", shown.length === 2 && shown[0] !== shown[1], shown);
  // An account WeChat will not let in on the web: the phone shows WeChat's refusal after the scan and never offers
  // Log in, so the web side sees "scanned" and then nothing. Say what that means instead of waiting in silence.
  check("the explanation fits the QR screen and names WeChat's words", NOT_CONFIRMED.length <= 500
    && NOT_CONFIRMED.includes("Dịch vụ này chưa sử dụng được") && NOT_CONFIRMED.includes("Official Account"), NOT_CONFIRMED.length);
  fake.logins = [201, 400, 200];
  shown.length = 0;
  let scans = 0;
  const died = await fails_with(signIn(new WebClient(opts), { onQr: (u) => shown.push(u), onScanned: () => { scans += 1; }, giveUpAt: Date.now() + 8000 }));
  check("a scanned QR that dies unconfirmed says why, with no new QR", died === NOT_CONFIRMED && shown.length === 1 && scans === 1, [died, shown]);
  fake.logins = [201];
  shown.length = 0;
  const t0 = Date.now();
  const stuck = await fails_with(signIn(new WebClient(opts), { onQr: (u) => shown.push(u), giveUpAt: Date.now() + 8000, scannedWaitMs: 1500 }));
  check("a scan left unconfirmed stops after the wait, not at the time-out", stuck === NOT_CONFIRMED && shown.length === 1 && Date.now() - t0 < 6000, [stuck, Date.now() - t0]);
  fake.logins = [];
  // that last sign-in made a new generation on the stand-in; the saved session below is generation 2 and still served
}

// ---- the MCP session ---------------------------------------------------------------------------------------------------
const s = new Session(opts);
s.start();
check("session opens on the saved sign-in", await until(() => s.state === "open"), [s.state, s.error]);
const st0 = await tool("wechat_status").run(s, {});
check("status: who, how many contacts", st0.state === "open" && st0.account === fake.uin && st0.name.startsWith("Quy") && st0.contacts_known >= 6, st0);

const seq0 = (await tool("wechat_get_updates").run(s, {})).latest_seq;
fake.push({ FromUserName: fake.u("lan"), ToUserName: fake.u("me"), Content: "shop ơi còn hàng không" });
fake.push({ FromUserName: fake.u("brand"), ToUserName: fake.u("me"), Content: "khuyến mãi" });
fake.push({ FromUserName: "@" + fake.u("room"), ToUserName: fake.u("me"), Content: `${fake.u("minh")}:<br/>chào nhóm` });
fake.push({ FromUserName: fake.u("lan"), ToUserName: fake.u("me"), MsgType: 3, Content: "&lt;msg&gt;" });
fake.push({ FromUserName: fake.u("me"), ToUserName: fake.u("lan"), Content: "còn em nhé (gõ trên điện thoại)" });
fake.push({ FromUserName: fake.u("me"), ToUserName: fake.u("me"), MsgType: 51, StatusNotifyUserName: fake.u("lan") });
let up;
check("messages arrive", await until(async () => {
  up = await tool("wechat_get_updates").run(s, { after_seq: seq0 });
  return up.events.length >= 4;
}), up);
const ev = up.events;
const lan = ev[0].chat_id;
check("customer text, under a lasting private chat id", ev[0].text === "shop ơi còn hàng không" && ev[0].is_person && !ev[0].from_me && ev[0].chat_name === "Chị Lan" && /^wx_[0-9a-f]{16}$/.test(lan), ev[0]);
check("official accounts are left out", !ev.some((e) => e.text === "khuyến mãi"));
check("group message with its sender", ev[1].is_group && ev[1].from === "Minh" && ev[1].text === "chào nhóm" && ev[1].chat_name === "Nhóm bán hàng", ev[1]);
check("customer image downloaded for the bot", ev[2].type === "image" && ev[2].media && fs.existsSync(ev[2].media) && ev[2].media.endsWith(".jpg"), ev[2]);
check("the owner typing on the phone is from_me, not Javis", ev[3].from_me && !ev[3].by_javis, ev[3]);
const lc = await tool("wechat_list_chats").run(s, { groups: "none" });
check("list chats: unread cleared by the owner's own answer", lc.chats.length === 1 && lc.chats[0].chat_id === lan && lc.chats[0].unread === 0 && lc.chats[0].last_message.startsWith("me: "), lc);
const sc = await tool("wechat_search_chats").run(s, { query: "minh" });
check("search finds a contact with no message yet", sc.matches.length === 1 && sc.matches[0].name === "Minh" && sc.matches[0].chat_id.startsWith("wx_"), sc);
const minh = sc.matches[0].chat_id;

// sending
const cold = await fails_with(tool("wechat_send_message").run(s, { chat_id: minh, text: "chào anh" }));
check("someone who never wrote needs first_contact", cold.includes("first_contact=true"), cold);
const r1 = await tool("wechat_send_message").run(s, { chat_id: lan, text: "Dạ còn ạ 😊" });
check("reply goes to this sign-in's id of the contact", r1.ok && fake.sent.at(-1).ToUserName === fake.u("lan") && fake.sent.at(-1).Content === "Dạ còn ạ 😊" && fake.sent.at(-1).FromUserName === fake.u("me"), fake.sent.at(-1));
check("non-ASCII goes out as UTF-8, not escapes", fake.sent.at(-1).raw.includes("Dạ còn ạ 😊"));
// WeChat echoing Javis's own message back must not look like the owner typing
const syncsBefore = fake.seen.calls.filter((c) => c.endsWith(" webwxsync")).length;
fake.push({ MsgId: r1.message_id, FromUserName: fake.u("me"), ToUserName: fake.u("lan"), Content: "Dạ còn ạ 😊" });
await until(() => fake.seen.calls.filter((c) => c.endsWith(" webwxsync")).length > syncsBefore);
await sleep(300);
const after = await tool("wechat_get_updates").run(s, { after_seq: ev.at(-1).seq });
check("Javis's own message is marked by_javis, once", after.events.length === 1 && after.events[0].by_javis && after.events[0].from_me, after.events);
const first = await tool("wechat_send_message").run(s, { chat_id: minh, text: "chào anh", first_contact: true });
check("explicit first contact goes", first.ok && fake.sent.at(-1).ToUserName === fake.u("minh"));
const linh = (await tool("wechat_search_chats").run(s, { query: "linh" })).matches;
const capped = await fails_with(tool("wechat_send_message").run(s, { chat_id: linh[0].chat_id, text: "hi", first_contact: true }));
check("new chats per day are capped", linh.length === 2 && capped.includes("new chats per day"), capped);
const bad = await fails_with(tool("wechat_send_message").run(s, { chat_id: "fmessage", text: "x" }));
check("service chats cannot be written to", bad.includes("cannot be written"), bad);

// files: only from the outbox, uploaded in pieces
const big = path.join(dirs().outbox, "anh.png");
fs.writeFileSync(big, Buffer.alloc(600 * 1024, 7));
const outside = path.join(dir, "secret.txt");
fs.writeFileSync(outside, "key");
const nope = await fails_with(tool("wechat_send_file").run(s, { chat_id: lan, path: outside }));
check("a file outside the outbox is refused", nope.includes("outbox"), nope);
const f1 = await tool("wechat_send_file").run(s, { chat_id: lan, path: big });
const pieces = fake.uploads.filter((x) => x.filename === "anh.png");
check("image uploaded in two pieces with the tickets", f1.ok && pieces.length === 2 && pieces[0].chunks === "2" && pieces[0].bytes + pieces[1].bytes === 600 * 1024
  && pieces[0].mediatype === "pic" && pieces[0].ticket === s.client.s.data_ticket && pieces[0].pass === s.client.s.pass_ticket && pieces[0].ticket === "DT2", pieces);
check("then sent as a picture", fake.sent.at(-1).call === "webwxsendmsgimg" && fake.sent.at(-1).MediaId.startsWith("@media_") && fake.sent.at(-1).ToUserName === fake.u("lan"), fake.sent.at(-1));
fs.writeFileSync(path.join(dirs().outbox, "bao <gia>.pdf"), "pdf");
await tool("wechat_send_file").run(s, { chat_id: lan, path: path.join(dirs().outbox, "bao <gia>.pdf") });
check("a document goes as a file card with its name escaped", fake.sent.at(-1).call === "webwxsendappmsg" && fake.sent.at(-1).Content.includes("<title>bao &lt;gia&gt;.pdf</title>") && fake.sent.at(-1).Type === 6, fake.sent.at(-1));
const limited = await fails_with(tool("wechat_send_message").run(s, { chat_id: lan, text: "tin thứ năm trong một phút" }));
check("replies per minute are capped", limited.includes("per minute"), limited);
await tool("wechat_mark_read").run(s, { chat_id: lan });
check("mark read tells WeChat which chat", fake.seen.notify.some((n) => n.code === 1 && n.to === fake.u("lan")), fake.seen.notify);

// WeChat ends the session, the same account signs in again: same connection, same chat ids
const oldLan = fake.u("lan");
fake.ended = true;
check("a session WeChat ended stops with the way out", await until(() => s.state === "logged_out") && s.error.includes("wechat_relogin"), [s.state, s.error]);
const dead = await fails_with(tool("wechat_send_message").run(s, { chat_id: lan, text: "x" }));
check("nothing is sent on an ended session", dead.includes("ended this web session"), dead);
fake.uin = "999";
fake.logins = [200];
const q1 = await tool("wechat_relogin").run(s, {});
check("re-login hands out WeChat's own QR picture", /^https:\/\/login\.weixin\.qq\.com\/qrcode\/uuid\d+==$/.test(q1.qr_image_url), q1);
check("another account scanning is turned away", await until(async () => ((await tool("wechat_status").run(s, {})).relogin || {}).failed) && s.state === "logged_out", await tool("wechat_status").run(s, {}));
fake.uin = "123456789";
fake.logins = [408, 200];
await tool("wechat_relogin").run(s, {});
check("the same account signs in again", await until(() => s.state === "open"), [s.state, s.error]);
check("its contacts have new session ids", fake.u("lan") !== oldLan && s.store.userFor(lan) === fake.u("lan"), [oldLan, fake.u("lan"), s.store.userFor(lan)]);
process.env.JAVIS_WECHAT_MAX_REPLIES_PER_MINUTE = "99";
s.budget.state.recent = [];
const r2 = await tool("wechat_send_message").run(s, { chat_id: lan, text: "em chào chị lần nữa" });
check("the old chat id still reaches the same person", r2.ok && fake.sent.at(-1).ToUserName === fake.u("lan"), fake.sent.at(-1));
const noop = await tool("wechat_relogin").run(s, {});
check("re-login on a live session does nothing", noop.state === "open" && !noop.qr_image_url, noop);

// a restart reads on from the saved store and session
s.close();
const s2 = new Session(opts);
s2.start();
check("a restart resumes the saved session", await until(() => s2.state === "open"), [s2.state, s2.error]);
const kept = await tool("wechat_get_messages").run(s2, { chat_id: lan, limit: 100 });
check("messages survive the restart", kept.messages.length >= 5 && kept.messages[0].text === "shop ơi còn hàng không", kept.messages.map((m) => m.text));
const mode = fs.statSync(dirs().session).mode & 0o777;
check("the session file is private (0600)", process.platform === "win32" || mode === 0o600, mode.toString(8));
s2.close();

await fake.close();
console.log(fails ? `\n${fails} failed` : "\nall passed");
process.exit(fails ? 1 : 0);
