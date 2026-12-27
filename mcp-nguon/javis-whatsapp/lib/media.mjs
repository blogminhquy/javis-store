// Download what people send (image, voice note, file, video), kept in store/media/ (the newest KEEP_FILES files).
// Two ways in: a live message in a private chat is downloaded as it arrives, up to MAX_BYTES, so the inbox bot can see
// or hear it; anything else (groups, albums, older messages) waits until `whatsapp_download_media` asks for it, up to
// MAX_ASKED_BYTES. For that the store keeps, per message, where WhatsApp holds the file and the key that opens it.
import fs from "node:fs";
import path from "node:path";
import { downloadMediaMessage, getContentType, normalizeMessageContent } from "@whiskeysockets/baileys";

export const MAX_BYTES = 16 * 1024 * 1024;
export const MAX_ASKED_BYTES = 50 * 1024 * 1024;
const PHONE_WAIT_MS = 45000;   // how long the owner's phone may take to upload an expired file again
const KEEP_FILES = 300;
const KINDS = new Set(["imageMessage", "audioMessage", "documentMessage", "videoMessage"]);
const EXT = {
  "image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif",
  "audio/ogg": ".ogg", "audio/mpeg": ".mp3", "audio/mp4": ".m4a", "audio/aac": ".aac",
  "video/mp4": ".mp4", "application/pdf": ".pdf",
};

// The media part of a message, or null when there is nothing worth downloading.
export function mediaOf(message) {
  const c = normalizeMessageContent(message);
  let type = c ? getContentType(c) : null;
  let m = type ? c[type] : null;
  if (type === "documentWithCaptionMessage") {
    const inner = normalizeMessageContent(m && m.message);
    type = inner ? getContentType(inner) : null;
    m = type ? inner[type] : null;
  }
  if (!type || !KINDS.has(type) || !m) return null;
  const size = Number(m.fileLength && m.fileLength.toNumber ? m.fileLength.toNumber() : m.fileLength) || 0;
  return { type, size, mimetype: String(m.mimetype || "").split(";")[0].trim().toLowerCase(), fileName: m.fileName || "", node: m };
}

// What a stored message keeps so its file can be fetched later: plain JSON, a few hundred bytes. null when there is no
// file or WhatsApp sent no key for it.
export function fileRefOf(message) {
  const info = mediaOf(message);
  if (!info || !info.node.mediaKey || !(info.node.directPath || info.node.url)) return null;
  return {
    type: info.type, mimetype: info.mimetype, name: info.fileName || undefined, size: info.size || undefined,
    key: Buffer.from(info.node.mediaKey).toString("base64"),
    path: info.node.directPath || undefined, url: info.node.url || undefined,
  };
}

// WhatsApp removes a file from its servers after some weeks. The owner's phone can upload it again, if it is online
// and still has it; without a limit that wait would never end.
function askPhone(sock) {
  return (message) => {
    let timer;
    const late = new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error("the phone did not answer")), PHONE_WAIT_MS);
    });
    return Promise.race([sock.updateMediaMessage(message), late]).finally(() => clearTimeout(timer));
  };
}

// The file of one stored message: the copy already on disk, or a fresh download from what `fileRefOf` kept.
// Returns the path and records it on the message; throws an Error the model can act on.
export async function fetchStored(rec, dir, sock, logger, get = downloadMediaMessage) {
  if (rec.media && fs.existsSync(rec.media)) return rec.media;
  const ref = rec.file;
  if (!ref) throw new Error("this message arrived before Javis could keep its file; ask the sender to send it again");
  const tooBig = `the file is over ${MAX_ASKED_BYTES / 1024 / 1024} MB; open it in WhatsApp`;
  if (ref.size > MAX_ASKED_BYTES) throw new Error(tooBig);
  const node = { mediaKey: Buffer.from(ref.key, "base64"), directPath: ref.path, url: ref.url || "", mimetype: ref.mimetype };
  let buf;
  try {
    buf = await get({ key: rec.key, message: { [ref.type]: node } }, "buffer", {}, { logger, reuploadRequest: askPhone(sock) });
  } catch (e) {
    throw new Error(`WhatsApp no longer gives this file (${e.message}). Open it on the phone, keep the phone online and try again, or ask the sender to send it again`);
  }
  if (!buf || !buf.length) throw new Error("WhatsApp sent an empty file");
  if (buf.length > MAX_ASKED_BYTES) throw new Error(tooBig);
  // the phone uploaded it again: remember the new place
  ref.path = node.directPath || undefined;
  ref.url = node.url || undefined;
  rec.media = save(dir, rec.id, { mimetype: ref.mimetype, fileName: ref.name || "" }, buf);
  return rec.media;
}

function safeName(id, info) {
  const base = String(id).replace(/[^A-Za-z0-9_-]/g, "").slice(0, 40) || String(Date.now());
  let ext = EXT[info.mimetype] || "";
  if (!ext && info.fileName) {
    const m = /\.([A-Za-z0-9]{1,6})$/.exec(info.fileName);
    ext = m ? "." + m[1].toLowerCase() : "";
  }
  return base + ext;
}

function prune(dir) {
  try {
    const files = fs.readdirSync(dir).map((f) => ({ f, t: fs.statSync(path.join(dir, f)).mtimeMs })).sort((a, b) => b.t - a.t);
    for (const x of files.slice(KEEP_FILES)) fs.rmSync(path.join(dir, x.f), { force: true });
  } catch {
    // a missed cleanup only costs disk space
  }
}

function save(dir, id, info, buf) {
  fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
  const file = path.join(dir, safeName(id, info));
  fs.writeFileSync(file, buf, { mode: 0o600 });
  prune(dir);
  return file;
}

// Download the media of `wam` into `dir`. Returns the file path, or "" with no exception when it is too big or fails.
export async function download(wam, dir, sock, logger) {
  const info = mediaOf(wam.message);
  if (!info) return "";
  if (info.size > MAX_BYTES) return "";
  const buf = await downloadMediaMessage(wam, "buffer", {}, { logger, reuploadRequest: sock.updateMediaMessage });
  if (!buf || buf.length > MAX_BYTES) return "";
  return save(dir, wam.key.id, info, buf);
}
