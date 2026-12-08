// Turn one WeChat Web message into the short text a model reads. Media is not downloaded here: an image becomes
// "[image]", a voice note "[voice message 0:12]".

// WeChat Web sends emoji as <span class="emoji emoji1f604"></span>; give back the character.
export function plain(s) {
  let t = String(s || "");
  t = t.replace(/<span[^>]*?class="emoji emoji([0-9a-fA-F]+)"[^>]*><\/span>/g, (all, hex) => {
    try {
      const parts = hex.length <= 5 ? [hex] : hex.length === 8 ? [hex.slice(0, 4), hex.slice(4)] : hex.length === 10 ? [hex.slice(0, 5), hex.slice(5)] : null;
      return parts ? String.fromCodePoint(...parts.map((p) => parseInt(p, 16))) : "";
    } catch {
      return "";
    }
  });
  return t.replace(/<br\s*\/?>/gi, "\n").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, "\"").replace(/&apos;/g, "'").replace(/&amp;/g, "&");
}

const xmlTag = (xml, name) => {
  const m = new RegExp(`<${name}(?:\\s[^>]*)?>([\\s\\S]*?)</${name}>`).exec(String(xml || ""));
  return m ? m[1].replace(/^\s*<!\[CDATA\[([\s\S]*?)\]\]>\s*$/, "$1").trim() : "";
};

const clock = (seconds) => {
  const n = Math.round(Number(seconds) || 0);
  return n > 0 ? ` ${Math.floor(n / 60)}:${String(n % 60).padStart(2, "0")}` : "";
};

const one = (s, max = 200) => String(s || "").replace(/\s+/g, " ").trim().slice(0, max);

// In a group, WeChat prefixes what someone else wrote with their id: "@abc123:<br/>hello".
export function splitGroupContent(content) {
  const m = /^(@[0-9a-zA-Z]+):(?:<br\s*\/?>|\n)([\s\S]*)$/.exec(String(content || ""));
  return m ? { sender: m[1], content: m[2] } : { sender: "", content: String(content || "") };
}

// Returns {type, text, media?} for a message worth keeping, {revoke: id} when it takes an earlier one back, or null
// for protocol noise. `content` is the message body with any group prefix already removed.
export function describe(m, content) {
  const type = Number(m.MsgType);
  const body = plain(content === undefined ? m.Content : content);
  switch (type) {
    case 1: {
      if (Number(m.SubMsgType) === 48) {
        const label = one(body.split("\n")[0].replace(/:$/, ""));
        return { type: "location", text: `[location${label ? ": " + label : ""}]` };
      }
      return { type: "text", text: body };
    }
    case 3:
      return { type: "image", text: "[image]", media: { kind: "image" } };
    case 34:
      return { type: "voice", text: `[voice message${clock((Number(m.VoiceLength) || 0) / 1000)}]`, media: { kind: "voice" } };
    case 43:
    case 62:
      return { type: "video", text: `[video${clock(m.PlayLength)}]`, media: { kind: "video" } };
    case 47:
      return { type: "sticker", text: "[sticker]" };
    case 42:
      return { type: "contact", text: `[contact card: ${one((m.RecommendInfo && m.RecommendInfo.NickName) || "?", 80)}]` };
    case 37: {
      const r = m.RecommendInfo || {};
      const said = one(r.Content, 200);
      return { type: "friend_request", text: `[friend request from ${one(r.NickName || "?", 80)}${said ? ": " + said : ""}]` };
    }
    case 48:
      return { type: "location", text: "[location]" };
    case 49: {
      const app = Number(m.AppMsgType);
      const title = one(plain(m.FileName) || xmlTag(body, "title"), 300);
      if (app === 6) {
        return { type: "file", text: `[file: ${title || "document"}]`, media: { kind: "file", media_id: String(m.MediaId || ""), file_name: title || "file" } };
      }
      if (app === 57) return { type: "text", text: title };   // a reply that quotes an earlier message
      if (app === 5) return { type: "link", text: `[link: ${title}] ${one(m.Url, 500)}`.trim() };
      if (app === 2000) return { type: "transfer", text: "[money transfer]" };
      if (app === 2001) return { type: "red_packet", text: "[red packet]" };
      if (app === 33 || app === 36) return { type: "mini_program", text: `[mini program: ${title}]` };
      if (app === 19) return { type: "history", text: `[forwarded chat history: ${title}]` };
      if (app === 8) return { type: "sticker", text: "[sticker]" };
      return { type: "shared", text: `[shared: ${title || "item"}]` };
    }
    case 50:
    case 52:
    case 53:
      return { type: "call", text: "[voice or video call]" };
    case 10000:
      return { type: "system", text: `[system] ${one(body.replace(/<[^>]+>/g, ""), 300)}` };
    case 10002: {
      const id = xmlTag(body, "msgid");
      return id ? { revoke: id } : null;
    }
    case 40:
    case 51:
    case 9999:
      return null;
    default:
      return { type: `type_${type}`, text: `[message of a kind this tool does not read (${type})]` };
  }
}
