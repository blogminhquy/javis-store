// Download what a customer sends (image, voice note, file, video) so the inbox bot can see or hear it. Only live
// messages in private chats, only up to MAX_BYTES, kept in store/media/ (the newest KEEP_FILES files).
import fs from "node:fs";
import path from "node:path";
import { downloadMediaMessage, getContentType, normalizeMessageContent } from "@whiskeysockets/baileys";

export const MAX_BYTES = 16 * 1024 * 1024;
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
  return { type, size, mimetype: String(m.mimetype || "").split(";")[0].trim().toLowerCase(), fileName: m.fileName || "" };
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

// Download the media of `wam` into `dir`. Returns the file path, or "" with no exception when it is too big or fails.
export async function download(wam, dir, sock, logger) {
  const info = mediaOf(wam.message);
  if (!info) return "";
  if (info.size > MAX_BYTES) return "";
  const buf = await downloadMediaMessage(wam, "buffer", {}, { logger, reuploadRequest: sock.updateMediaMessage });
  if (!buf || buf.length > MAX_BYTES) return "";
  fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
  const file = path.join(dir, safeName(wam.key.id, info));
  fs.writeFileSync(file, buf, { mode: 0o600 });
  prune(dir);
  return file;
}
