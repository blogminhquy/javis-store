// A stand-in for WeChat's web hosts, on 127.0.0.1, for test/tools.test.mjs. It speaks just enough of the web protocol
// to check what javis-wechat SENDS (headers, cookies, bodies, upload pieces) and how it reads the answers.
// Every real host is a path prefix here: https://wx2.qq.com/x  ->  http://127.0.0.1:<port>/wx2.qq.com/x
import http from "node:http";

export async function startFake() {
  const f = {
    port: 0,
    uuid: 0,
    logins: [],            // codes the next login polls answer, e.g. [408, 201, 200]
    refuse: null,          // {ret, message}: WeChat refuses this account on the web
    uin: "123456789",
    generation: 1,         // bumps at every sign-in: per-session contact ids change with it
    ended: false,          // true: every call says the session is over
    queue: [],             // messages waiting for the next sync
    sent: [],              // what the client sent (text, image, file)
    uploads: [],           // upload pieces received
    seen: { uos: 0, cookie: "", passTicket: "", notify: [], calls: [] },
    contacts: [],
    msgId: 1000,
  };
  const u = (name) => `@${name}${f.generation}`;   // per-session id
  f.u = u;
  f.push = (m) => f.queue.push({ MsgId: String(++f.msgId), CreateTime: Math.floor(Date.now() / 1000), MsgType: 1, Content: "", ...m });

  const book = () => [
    { UserName: u("lan"), NickName: "Lan Nguyen", RemarkName: "Chị Lan", Sex: 2, Province: "", City: "", VerifyFlag: 0 },
    { UserName: u("minh"), NickName: "Minh", RemarkName: "", Sex: 1, Province: "Hanoi", City: "", VerifyFlag: 0 },
    { UserName: u("linh_a"), NickName: "Linh", RemarkName: "", Sex: 2, Province: "", City: "", VerifyFlag: 0 },
    { UserName: u("linh_b"), NickName: "Linh", RemarkName: "", Sex: 2, Province: "", City: "", VerifyFlag: 0 },
    { UserName: u("brand"), NickName: "Some Brand", RemarkName: "", VerifyFlag: 24 },
    { UserName: "@" + u("room"), NickName: "Nhóm bán hàng", RemarkName: "", MemberCount: 0, MemberList: [] },
    ...f.contacts,
  ];

  const ok = (extra = {}) => JSON.stringify({ BaseResponse: { Ret: f.ended ? 1101 : 0, ErrMsg: "" }, ...extra });
  const syncKey = () => ({ Count: 2, List: [{ Key: 1, Val: 700 + f.msgId }, { Key: 2, Val: 800 + f.msgId }] });

  const server = http.createServer((req, res) => {
    const chunks = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", () => {
      const raw = Buffer.concat(chunks);
      const url = new URL(req.url, "http://x");
      const [, host, ...rest] = url.pathname.split("/");
      const p = "/" + rest.join("/");
      const q = url.searchParams;
      const name = rest[rest.length - 1];
      f.seen.calls.push(`${host} ${name}`);
      let body = {};
      if (/json/.test(req.headers["content-type"] || "")) {
        try {
          body = JSON.parse(raw.toString("utf8"));
        } catch {
          body = {};
        }
      }
      const send = (text, headers = {}, status = 200) => {
        res.writeHead(status, { "content-type": "text/plain; charset=utf-8", ...headers });
        res.end(text);
      };
      if (host === "login.wx.qq.com" && name === "jslogin") {
        f.uuid += 1;
        return send(`window.QRLogin.code = 200; window.QRLogin.uuid = "uuid${f.uuid}==";`);
      }
      if (host === "login.wx.qq.com" && name === "login") {
        const code = f.logins.length ? f.logins.shift() : 408;
        if (code === 200) {
          return send(`window.code=200;\nwindow.redirect_uri="https://wx2.qq.com/cgi-bin/mmwebwx-bin/webwxnewloginpage?ticket=T1&uuid=${q.get("uuid")}&lang=en_US&scan=1";`);
        }
        if (code === 201) return send("window.code=201;window.userAvatar = 'data:img/jpg;base64,AAAA';");
        if (code === 666) return send("window.code=200;\nwindow.redirect_uri=\"https://evil.example.com/steal?ticket=T1\";");
        return send(`window.code=${code};`);
      }
      if (name === "webwxnewloginpage") {
        if (req.headers.extspam && req.headers["client-version"] === "2.0.0") f.seen.uos += 1;
        f.seen.referer = req.headers.referer || "";
        if (f.refuse) {
          return send(`<error><ret>${f.refuse.ret}</ret><message>${f.refuse.message}</message></error>`, {}, 301);
        }
        f.generation += 1;
        f.ended = false;
        return send(
          `<error><ret>0</ret><message></message><skey>@crypt_skey${f.generation}</skey><wxsid>SID${f.generation}</wxsid>`
          + `<wxuin>${f.uin}</wxuin><pass_ticket>p%2Bt%2F${f.generation}</pass_ticket><isgrayscale>1</isgrayscale></error>`,
          {
            location: "https://wx2.qq.com/",
            "set-cookie": [`wxuin=${f.uin}; Domain=wx2.qq.com; Path=/`, `wxsid=SID${f.generation}; Path=/`, `webwx_data_ticket=DT${f.generation}; Domain=.qq.com; Path=/`],
          }, 301);
      }
      f.seen.cookie = req.headers.cookie || "";
      if (name === "webwxinit") {
        f.seen.passTicket = q.get("pass_ticket");
        f.seen.initSid = body.BaseRequest && body.BaseRequest.Sid;
        return send(ok({
          User: { UserName: u("me"), NickName: "Quy <span class=\"emoji emoji1f604\"></span>", Uin: Number(f.uin) },
          SyncKey: syncKey(), SKey: `@crypt_skey${f.generation}`, ContactList: [book()[0]],
        }));
      }
      if (name === "webwxstatusnotify") {
        f.seen.notify.push({ code: body.Code, to: body.ToUserName });
        return send(ok());
      }
      if (name === "webwxgetcontact") return send(ok({ MemberCount: book().length, MemberList: book(), Seq: 0 }));
      if (name === "webwxbatchgetcontact") {
        const list = (body.List || []).map((x) => (x.UserName.startsWith("@@")
          ? { UserName: x.UserName, NickName: "Nhóm bán hàng", MemberCount: 2, MemberList: [{ UserName: u("minh"), NickName: "Minh", DisplayName: "" }, { UserName: u("lan"), NickName: "Lan Nguyen", DisplayName: "Lan shop" }] }
          : { UserName: x.UserName, NickName: "Người lạ", RemarkName: "", Sex: 0 }));
        return send(ok({ Count: list.length, ContactList: list }));
      }
      if (host.startsWith("webpush.") && name === "synccheck") {
        if (f.ended) return send("window.synccheck={retcode:\"1101\",selector:\"0\"}");
        const answer = () => send(`window.synccheck={retcode:"0",selector:"${f.queue.length ? 2 : 0}"}`);
        if (f.queue.length) return answer();
        return setTimeout(answer, 150);
      }
      if (name === "webwxsync") {
        const list = f.queue.splice(0);
        return send(ok({ AddMsgCount: list.length, AddMsgList: list, ModContactCount: 0, ModContactList: [], SyncKey: syncKey(), SyncCheckKey: syncKey() }));
      }
      if (name === "webwxsendmsg" || name === "webwxsendmsgimg" || name === "webwxsendappmsg" || name === "webwxsendvideomsg" || name === "webwxsendemoticon") {
        const id = String(++f.msgId);
        f.sent.push({ call: name, id, ...body.Msg, raw: raw.toString("utf8") });
        return send(ok({ MsgID: id, LocalID: body.Msg && body.Msg.LocalID }));
      }
      if (host.startsWith("file.") && name === "webwxuploadmedia") {
        const text = raw.toString("latin1");
        const field = (k) => (new RegExp(`name="${k}"\\r\\n\\r\\n([^\\r]*)`).exec(text) || [, ""])[1];
        const part = /name="filename"; filename="([^"]*)"\r\nContent-Type: ([^\r]*)\r\n\r\n/.exec(text);
        const start = part ? text.indexOf(part[0]) + part[0].length : 0;
        const end = text.lastIndexOf("\r\n--");
        f.uploads.push({
          chunk: field("chunk"), chunks: field("chunks"), size: Number(field("size")), mediatype: field("mediatype"),
          ticket: field("webwx_data_ticket"), pass: field("pass_ticket"), filename: part ? part[1] : "", bytes: end - start,
          request: field("uploadmediarequest"),
        });
        const got = f.uploads.filter((x) => x.filename === (part ? part[1] : "")).reduce((n, x) => n + x.bytes, 0);
        return send(ok(got >= Number(field("size")) ? { MediaId: "@media_" + f.uploads.length } : {}));
      }
      if (name === "webwxgetmsgimg") {
        res.writeHead(200, { "content-type": "image/jpeg" });
        return res.end(Buffer.from([0xff, 0xd8, 0xff, 0xe0, 1, 2, 3, 4]));
      }
      if (name === "webwxgetvoice") {
        res.writeHead(200, { "content-type": "audio/mp3" });
        return res.end(Buffer.from("ID3fake"));
      }
      return send(JSON.stringify({ BaseResponse: { Ret: -1, ErrMsg: "fake: unknown call " + p } }));
    });
  });
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  f.port = server.address().port;
  f.mapUrl = (url) => {
    const x = new URL(url);
    return `http://127.0.0.1:${f.port}/${x.hostname}${x.pathname}${x.search}`;
  };
  f.close = () => new Promise((r) => {
    server.closeAllConnections();
    server.close(r);
  });
  return f;
}
