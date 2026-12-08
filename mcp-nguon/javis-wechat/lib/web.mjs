// The WeChat Web protocol: what the browser client at wx.qq.com / web.wechat.com speaks. Plain HTTPS, JSON bodies and
// cookies, nothing else, so this file has no dependency and can be read in one sitting.
//
// UNOFFICIAL. Tencent publishes no API for a personal account. This file signs in the way the WeChat desktop client
// for UOS (a Linux desktop) does on the web endpoints, which is the one web sign-in WeChat still lets most accounts
// use. The request shapes follow the open-source wechat4u library (MIT, github.com/nodeWechat/wechat4u), rewritten
// here without its dependencies.
//
// It talks ONLY to WeChat's own hosts (see HOST_OK): the session cookies are never sent anywhere else.
import crypto from "node:crypto";

export const VERSION = "1.0.0";

const APPID = "wx782c26e4c19acffb";   // the app id of WeChat Web itself
const LOGIN_HOST = "login.wx.qq.com";
const UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/111.0.0.0 Safari/537.36";
// The two headers the UOS desktop client sends when it finishes a web sign-in. Constants of that client, the same for
// every account; they carry nothing about this machine or its owner.
const UOS_HEADERS = {
  "client-version": "2.0.0",
  referer: "https://wx.qq.com/?&lang=zh_CN&target=t",
  extspam: "Go8FCIkFEokFCggwMDAwMDAwMRAGGvAESySibk50w5Wb3uTl2c2h64jVVrV7gNs06GFlWplHQbY/5FfiO++1yH4ykCyNPWKXmco+wfQzK5R98D3so7rJ5LmGFvBLjGceleySrc3SOf2Pc1gVehzJgODeS0lDL3/I/0S2SSE98YgKleq6Uqx6ndTy9yaL9qFxJL7eiA/R3SEfTaW1SBoSITIu+EEkXff+Pv8NHOk7N57rcGk1w0ZzRrQDkXTOXFN2iHYIzAAZPIOY45Lsh+A4slpgnDiaOvRtlQYCt97nmPLuTipOJ8Qc5pM7ZsOsAPPrCQL7nK0I7aPrFDF0q4ziUUKettzW8MrAaiVfmbD1/VkmLNVqqZVvBCtRblXb5FHmtS8FxnqCzYP4WFvz3T0TcrOqwLX1M/DQvcHaGGw0B0y4bZMs7lVScGBFxMj3vbFi2SRKbKhaitxHfYHAOAa0X7/MSS0RNAjdwoyGHeOepXOKY+h3iHeqCvgOH6LOifdHf/1aaZNwSkGotYnYScW8Yx63LnSwba7+hESrtPa/huRmB9KWvMCKbDThL/nne14hnL277EDCSocPu3rOSYjuB9gKSOdVmWsj9Dxb/iZIe+S6AiG29Esm+/eUacSba0k8wn5HhHg9d4tIcixrxveflc8vi2/wNQGVFNsGO6tB5WF0xf/plngOvQ1/ivGV/C1Qpdhzznh0ExAVJ6dwzNg7qIEBaw+BzTJTUuRcPk92Sn6QDn2Pu3mpONaEumacjW4w6ipPnPw+g2TfywJjeEcpSZaP4Q3YV5HG8D6UjWA4GSkBKculWpdCMadx0usMomsSS/74QgpYqcPkmamB4nVv1JxczYITIqItIKjD35IGKAUwAA==",
};

// Every host this tool may talk to: wx.qq.com, wx2.qq.com, web.wechat.com... and their login./file./webpush. twins.
const HOST_OK = /^(?:(?:login|file|webpush)\.)?(?:wx\d?|web\d?)\.(?:qq|wechat)\.com$/;
const MAIN_HOST = /^(wx\d?|web\d?)(\.qq\.com|\.wechat\.com)$/;

// Ret codes that mean "this web session is over" (signed out on the phone, signed in elsewhere, cookies expired).
const ENDED = new Set([1100, 1101, 1102]);

export const CHUNK = 512 * 1024;
export const MAX_MEDIA = 16 * 1024 * 1024;

export class LoggedOut extends Error {
  constructor(code) {
    super(`WeChat ended this web session (code ${code})`);
    this.code = code;
  }
}

export class WeChatError extends Error {
  constructor(message, ret) {
    super(message);
    this.ret = ret;
  }
}

const sha1 = (s) => crypto.createHash("sha1").update(String(s)).digest("hex");

export const newDeviceId = () => "e" + String(Math.random().toFixed(15)).slice(2, 17);

const clientMsgId = () => String(Date.now()) + String(Math.random().toFixed(4)).slice(2, 6);

const tag = (xml, name) => {
  const m = new RegExp(`<${name}>([\\s\\S]*?)</${name}>`).exec(String(xml || ""));
  return m ? m[1].replace(/^<!\[CDATA\[([\s\S]*)\]\]>$/, "$1") : undefined;
};

// `window.code=200;` / `window.redirect_uri="https://...";` / `window.QRLogin.uuid = "abc";`
const jsVar = (text, name) => {
  const m = new RegExp(name.replace(/\./g, "\\.") + "\\s*=\\s*(?:\"([^\"]*)\"|'([^']*)'|(-?\\d+))").exec(String(text || ""));
  return m ? (m[1] ?? m[2] ?? m[3]) : undefined;
};

const xmlEscape = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/'/g, "&apos;").replace(/"/g, "&quot;");

// The hosts of one account. WeChat puts an account on one of a few web hosts and says which at sign-in.
export function hostsFor(host) {
  const m = MAIN_HOST.exec(String(host || ""));
  if (!m) throw new WeChatError(`WeChat sent an unexpected web host (${String(host).slice(0, 60)}); refusing to use it`);
  const known = m[2] === ".qq.com" ? ["wx", "wx2", "wx8"] : ["web", "web2"];
  const prefix = known.includes(m[1]) ? m[1] : known[0];
  const side = prefix + m[2];
  return {
    host,
    base: `https://${host}/cgi-bin/mmwebwx-bin`,
    file: `https://file.${side}/cgi-bin/mmwebwx-bin`,
    push: `https://webpush.${side}/cgi-bin/mmwebwx-bin`,
  };
}

export function emptySession() {
  return {
    host: "", cookies: {}, uuid: "", skey: "", sid: "", uin: "", pass_ticket: "", data_ticket: "",
    device_id: newDeviceId(), sync_key: { Count: 0, List: [] }, sync_check_key: "", user: null, saved_at: 0,
  };
}

export const MIME = {
  jpg: "image/jpeg", jpeg: "image/jpeg", png: "image/png", bmp: "image/bmp", gif: "image/gif", webp: "image/webp",
  mp4: "video/mp4", pdf: "application/pdf", txt: "text/plain", csv: "text/csv", zip: "application/zip",
  doc: "application/msword", xls: "application/vnd.ms-excel", ppt: "application/vnd.ms-powerpoint",
  docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  pptx: "application/vnd.openxmlformats-officedocument.presentationml.presentation",
  mp3: "audio/mpeg", m4a: "audio/mp4",
};

export class WebClient {
  // `mapUrl` and `fetchImpl` exist for the tests (a local stand-in for WeChat's hosts). Real use passes neither.
  constructor({ session, lang, mapUrl, fetchImpl } = {}) {
    this.s = session || emptySession();
    if (!this.s.device_id) this.s.device_id = newDeviceId();
    if (!this.s.cookies) this.s.cookies = {};
    this.lang = lang || process.env.JAVIS_WECHAT_LANG || "en_US";
    this.mapUrl = mapUrl || ((u) => u);
    this.fetch = fetchImpl || globalThis.fetch;
  }

  get signedIn() {
    return !!(this.s.host && this.s.sid && this.s.uin && this.s.skey);
  }

  get me() {
    return (this.s.user && this.s.user.UserName) || "";
  }

  hosts() {
    return hostsFor(this.s.host);
  }

  baseRequest() {
    return { Uin: Number(this.s.uin), Sid: this.s.sid, Skey: this.s.skey, DeviceID: this.s.device_id };
  }

  // ---- HTTP --------------------------------------------------------------------------------------------------

  async raw(url, { method = "GET", params, json, body, headers, timeout = 60000 } = {}) {
    const u = new URL(url);
    for (const [k, v] of Object.entries(params || {})) u.searchParams.set(k, String(v));
    if (u.protocol !== "https:" || !HOST_OK.test(u.hostname)) {
      throw new WeChatError(`refusing to call ${u.hostname}: not a WeChat web host`);
    }
    const h = { "user-agent": UA, accept: "application/json, text/plain, */*", ...(headers || {}) };
    const cookie = Object.entries(this.s.cookies).map(([k, v]) => `${k}=${v}`).join("; ");
    if (cookie) h.cookie = cookie;
    let payload = body;
    if (json !== undefined) {
      payload = JSON.stringify(json);
      h["content-type"] = "application/json;charset=UTF-8";
    }
    // "manual": a redirect is never followed, so the cookies cannot be carried to a host WeChat points at.
    const res = await this.fetch(this.mapUrl(u.toString()), {
      method, headers: h, body: payload, redirect: "manual", signal: AbortSignal.timeout(timeout),
    });
    const set = typeof res.headers.getSetCookie === "function" ? res.headers.getSetCookie() : [];
    for (const line of set) {
      const m = /^\s*([^=;\s]+)\s*=\s*([^;]*)/.exec(line);
      if (!m) continue;
      if (m[2] === "" || /^EXPIRED$/i.test(m[2])) delete this.s.cookies[m[1]];
      else this.s.cookies[m[1]] = m[2];
    }
    return res;
  }

  async text(url, opts) {
    const res = await this.raw(url, opts);
    return res.text();
  }

  // One JSON call of the web API. Throws LoggedOut when the session is over, WeChatError on any other refusal.
  async api(url, opts, what) {
    const res = await this.raw(url, opts);
    const body = await res.text();
    let d;
    try {
      d = JSON.parse(body);
    } catch {
      throw new WeChatError(`${what}: WeChat answered something unreadable (HTTP ${res.status})`);
    }
    const ret = Number(d && d.BaseResponse ? d.BaseResponse.Ret : -1);
    if (ENDED.has(ret)) throw new LoggedOut(ret);
    if (ret !== 0) {
      const why = d && d.BaseResponse && d.BaseResponse.ErrMsg ? `: ${String(d.BaseResponse.ErrMsg).slice(0, 200)}` : "";
      throw new WeChatError(`${what}: WeChat refused (code ${ret}${why})`, ret);
    }
    return d;
  }

  // ---- sign-in -------------------------------------------------------------------------------------------------

  // A fresh sign-in id. The QR code to show is `qrText(uuid)`.
  async getUuid() {
    const text = await this.text(`https://${LOGIN_HOST}/jslogin`, {
      params: {
        appid: APPID, fun: "new", lang: this.lang, _: Date.now(),
        redirect_uri: "https://wx.qq.com/cgi-bin/mmwebwx-bin/webwxnewloginpage?mod=desktop",
      },
      timeout: 20000,
    });
    const code = jsVar(text, "window.QRLogin.code");
    const uuid = jsVar(text, "window.QRLogin.uuid");
    if (code !== "200" || !uuid || !/^[A-Za-z0-9_=-]{6,64}$/.test(uuid)) {
      throw new WeChatError(`WeChat gave no sign-in code (answer ${code || "empty"})`);
    }
    this.s.uuid = uuid;
    return uuid;
  }

  // One long poll (about 25 seconds). {code: 408} nothing yet, {code: 201} scanned and waiting for the tap on the
  // phone, {code: 200, redirect} confirmed, anything else: this QR is dead.
  async checkLogin(scanned) {
    const text = await this.text(`https://${LOGIN_HOST}/cgi-bin/mmwebwx-bin/login`, {
      params: { loginicon: "true", uuid: this.s.uuid, tip: scanned ? 0 : 1, r: ~Date.now(), _: Date.now() },
      timeout: 45000,
    });
    const code = Number(jsVar(text, "window.code") || 0);
    return { code, redirect: code === 200 ? jsVar(text, "window.redirect_uri") : undefined };
  }

  // Trade the confirmed scan for the session. WeChat answers with a small XML: <ret>0</ret> plus the keys, or the
  // reason it refuses this account on the web.
  async finishLogin(redirect) {
    let u;
    try {
      u = new URL(String(redirect || ""));
    } catch {
      throw new WeChatError("WeChat sent no address to finish the sign-in");
    }
    this.s.host = hostsFor(u.hostname).host;
    const res = await this.raw(u.toString(), { headers: UOS_HEADERS, timeout: 30000 });
    const xml = await res.text();
    const ret = tag(xml, "ret");
    if (ret === undefined) throw new WeChatError(`WeChat answered something unreadable at sign-in (HTTP ${res.status})`);
    if (ret !== "0") {
      const said = String(tag(xml, "message") || "").replace(/\s+/g, " ").trim().slice(0, 300);
      throw new WeChatError(
        `WeChat refuses web sign-in for this account (code ${ret})${said ? ": " + said : ""}. `
        + "WeChat blocks its web sign-in for many accounts (new ones, ones without real-name verification, ones it "
        + "flagged). Nothing on this machine can change that; this connection cannot work with that account.", Number(ret));
    }
    const c = this.s.cookies;
    this.s.skey = tag(xml, "skey") || "";
    this.s.sid = tag(xml, "wxsid") || c.wxsid || "";
    this.s.uin = tag(xml, "wxuin") || c.wxuin || "";
    this.s.data_ticket = c.webwx_data_ticket || "";
    // WeChat hands the pass ticket URL-encoded; keep the plain value and let every request encode it once.
    const ticket = tag(xml, "pass_ticket") || "";
    try {
      this.s.pass_ticket = decodeURIComponent(ticket);
    } catch {
      this.s.pass_ticket = ticket;
    }
    if (!this.signedIn) throw new WeChatError("WeChat accepted the scan but sent an incomplete session");
  }

  // Start (or resume) the session: who I am, the sync key, the chats WeChat thinks are recent.
  async init() {
    const d = await this.api(`${this.hosts().base}/webwxinit`, {
      method: "POST", params: { r: Math.ceil(Date.now() / -1579), pass_ticket: this.s.pass_ticket, lang: this.lang },
      json: { BaseRequest: this.baseRequest() }, timeout: 30000,
    }, "start");
    this.s.skey = d.SKey || this.s.skey;
    this.updateSyncKey(d);
    if (d.User && d.User.UserName) {
      this.s.user = { UserName: d.User.UserName, NickName: String(d.User.NickName || ""), Uin: d.User.Uin || Number(this.s.uin) || 0 };
    }
    this.s.data_ticket = this.s.cookies.webwx_data_ticket || this.s.data_ticket;
    return d;
  }

  updateSyncKey(d) {
    if (d.SyncKey && Array.isArray(d.SyncKey.List) && d.SyncKey.List.length) this.s.sync_key = d.SyncKey;
    const forCheck = d.SyncCheckKey && Array.isArray(d.SyncCheckKey.List) && d.SyncCheckKey.List.length
      ? d.SyncCheckKey : (!this.s.sync_check_key ? d.SyncKey : null);
    if (forCheck && Array.isArray(forCheck.List)) this.s.sync_check_key = forCheck.List.map((k) => `${k.Key}_${k.Val}`).join("|");
  }

  // code 3: "this web client is up"; code 1 with `to`: "I read this chat".
  async statusNotify(code = 3, to = "") {
    await this.api(`${this.hosts().base}/webwxstatusnotify`, {
      method: "POST", params: { pass_ticket: this.s.pass_ticket, lang: this.lang },
      json: { BaseRequest: this.baseRequest(), Code: code, FromUserName: this.me, ToUserName: to || this.me, ClientMsgId: Date.now() },
      timeout: 20000,
    }, "status");
  }

  // The whole address book (friends, saved groups, official accounts), page by page.
  async getContacts() {
    const all = [];
    let seq = 0;
    for (let page = 0; page < 200; page += 1) {
      const d = await this.api(`${this.hosts().base}/webwxgetcontact`, {
        params: { seq, skey: this.s.skey, r: Date.now(), lang: this.lang }, timeout: 60000,
      }, "contacts");
      all.push(...(d.MemberList || []));
      seq = Number(d.Seq) || 0;
      if (!seq) break;
    }
    return all;
  }

  // Details of contacts the address book did not carry (a group's members, someone met through a message).
  async batchGetContact(userNames) {
    const list = (userNames || []).slice(0, 50).map((UserName) => ({ UserName, EncryChatRoomId: "" }));
    if (!list.length) return [];
    const d = await this.api(`${this.hosts().base}/webwxbatchgetcontact`, {
      method: "POST", params: { type: "ex", r: Date.now(), pass_ticket: this.s.pass_ticket, lang: this.lang },
      json: { BaseRequest: this.baseRequest(), Count: list.length, List: list }, timeout: 30000,
    }, "contact details");
    return d.ContactList || [];
  }

  // ---- receiving -----------------------------------------------------------------------------------------------

  // The long poll. Returns the selector: 0 = nothing new, anything else = call sync().
  async syncCheck() {
    const text = await this.text(`${this.hosts().push}/synccheck`, {
      params: {
        r: Date.now(), skey: this.s.skey, sid: this.s.sid, uin: this.s.uin, deviceid: this.s.device_id,
        synckey: this.s.sync_check_key, _: Date.now(),
      },
      timeout: 45000,
    });
    const m = /retcode\s*:\s*"?(\d+)"?\s*,\s*selector\s*:\s*"?(\d+)"?/.exec(text);
    if (!m) return 0;   // an empty answer now and then is normal; the next poll tells
    const ret = Number(m[1]);
    if (ENDED.has(ret)) throw new LoggedOut(ret);
    if (ret !== 0) throw new WeChatError(`WeChat refused the message check (code ${ret})`, ret);
    return Number(m[2]);
  }

  async sync() {
    const d = await this.api(`${this.hosts().base}/webwxsync`, {
      method: "POST", params: { sid: this.s.sid, skey: this.s.skey, pass_ticket: this.s.pass_ticket, lang: this.lang },
      json: { BaseRequest: this.baseRequest(), SyncKey: this.s.sync_key, rr: ~Date.now() }, timeout: 30000,
    }, "sync");
    this.updateSyncKey(d);
    this.s.skey = d.SKey || this.s.skey;
    return d;
  }

  // ---- sending -------------------------------------------------------------------------------------------------

  async sendMsg(path, params, msg, what) {
    const id = clientMsgId();
    const d = await this.api(`${this.hosts().base}/${path}`, {
      method: "POST", params: { pass_ticket: this.s.pass_ticket, lang: this.lang, ...params },
      json: { BaseRequest: this.baseRequest(), Scene: 0, Msg: { ...msg, FromUserName: this.me, LocalID: id, ClientMsgId: id } },
      timeout: 30000,
    }, what);
    return { id: String(d.MsgID || ""), local_id: id };
  }

  sendText(to, text) {
    return this.sendMsg("webwxsendmsg", {}, { Type: 1, Content: String(text), ToUserName: to }, "send");
  }

  // Upload in 512 KB pieces, as the web client does. Returns what the matching send call needs.
  async uploadMedia(buf, name, to) {
    const size = buf.length;
    if (!size) throw new WeChatError("the file is empty");
    if (size > MAX_MEDIA) throw new WeChatError("the file is over 16 MB");
    const ext = (/\.([A-Za-z0-9]{1,8})$/.exec(name) || [, ""])[1].toLowerCase();
    const type = MIME[ext] || "application/octet-stream";
    const mediatype = ["bmp", "jpeg", "jpg", "png"].includes(ext) ? "pic" : ext === "mp4" ? "video" : "doc";
    const request = JSON.stringify({
      UploadType: 2, BaseRequest: this.baseRequest(), ClientMediaId: Date.now(), TotalLen: size, StartPos: 0,
      DataLen: size, MediaType: 4, FromUserName: this.me, ToUserName: to || this.me,
      FileMd5: crypto.createHash("md5").update(buf).digest("hex"),
    });
    const chunks = Math.ceil(size / CHUNK);
    let mediaId = "";
    for (let i = 0; i < chunks; i += 1) {
      const form = new FormData();
      form.append("id", "WU_FILE_0");
      form.append("name", name);
      form.append("type", type);
      form.append("lastModifiedDate", new Date().toUTCString());
      form.append("size", String(size));
      if (chunks > 1) {
        form.append("chunks", String(chunks));
        form.append("chunk", String(i));
      }
      form.append("mediatype", mediatype);
      form.append("uploadmediarequest", request);
      form.append("webwx_data_ticket", this.s.data_ticket);
      form.append("pass_ticket", this.s.pass_ticket);
      form.append("filename", new Blob([buf.subarray(i * CHUNK, Math.min(size, (i + 1) * CHUNK))], { type }), name);
      const d = await this.api(`${this.hosts().file}/webwxuploadmedia`, { method: "POST", params: { f: "json" }, body: form, timeout: 120000 }, "upload");
      mediaId = d.MediaId || mediaId;
    }
    if (!mediaId) throw new WeChatError("WeChat took the file but gave no id for it");
    return { mediaId, mediatype, ext, size, name };
  }

  // Send an uploaded file the way its kind needs: picture, video, animated sticker (gif) or document.
  sendMedia(to, up) {
    const p = { fun: "async", f: "json" };
    if (up.mediatype === "pic") return this.sendMsg("webwxsendmsgimg", p, { Type: 3, MediaId: up.mediaId, ToUserName: to }, "send image");
    if (up.mediatype === "video") return this.sendMsg("webwxsendvideomsg", p, { Type: 43, MediaId: up.mediaId, ToUserName: to }, "send video");
    if (up.ext === "gif") return this.sendMsg("webwxsendemoticon", { fun: "sys" }, { Type: 47, EmojiFlag: 2, MediaId: up.mediaId, ToUserName: to }, "send gif");
    const content = `<appmsg appid='wxeb7ec651dd0aefa9' sdkver=''><title>${xmlEscape(up.name)}</title><des></des><action></action>`
      + `<type>6</type><content></content><url></url><lowurl></lowurl><appattach><totallen>${up.size}</totallen>`
      + `<attachid>${xmlEscape(up.mediaId)}</attachid><fileext>${xmlEscape(up.ext)}</fileext></appattach><extinfo></extinfo></appmsg>`;
    return this.sendMsg("webwxsendappmsg", p, { Type: 6, Content: content, ToUserName: to }, "send file");
  }

  // ---- media people sent ---------------------------------------------------------------------------------------

  // `m`: what the store kept of the message ({kind, msg_id, media_id, file_name, from}). Returns {data, type} or null
  // when it is too big or WeChat no longer has it.
  async getMedia(m) {
    const base = this.hosts().base;
    let url;
    let opts = { timeout: 120000 };
    if (m.kind === "image") url = `${base}/webwxgetmsgimg`, opts.params = { MsgID: m.msg_id, skey: this.s.skey };
    else if (m.kind === "voice") url = `${base}/webwxgetvoice`, opts.params = { msgid: m.msg_id, skey: this.s.skey };
    else if (m.kind === "video") url = `${base}/webwxgetvideo`, opts.params = { msgid: m.msg_id, skey: this.s.skey }, opts.headers = { range: "bytes=0-" };
    else if (m.kind === "file") {
      url = `${this.hosts().file}/webwxgetmedia`;
      opts.params = {
        sender: m.from, mediaid: m.media_id, filename: m.file_name, fromuser: this.me,
        pass_ticket: this.s.pass_ticket, webwx_data_ticket: this.s.data_ticket,
      };
    } else return null;
    const res = await this.raw(url, opts);
    if (res.status !== 200 && res.status !== 206) return null;
    if (Number(res.headers.get("content-length") || 0) > MAX_MEDIA) return null;
    const data = Buffer.from(await res.arrayBuffer());
    if (!data.length || data.length > MAX_MEDIA) return null;
    return { data, type: String(res.headers.get("content-type") || "").split(";")[0].trim().toLowerCase() };
  }
}

export const qrText = (uuid) => `https://login.weixin.qq.com/l/${uuid}`;
// The same QR as a picture served by WeChat itself, for a sign-in started from a chat instead of the QR screen.
export const qrImageUrl = (uuid) => `https://login.weixin.qq.com/qrcode/${uuid}`;

// A short stable name for one sign-in session's contact id, used where a contact has no lasting identity.
export const shortHash = (s, n = 12) => sha1(s).slice(0, n);
