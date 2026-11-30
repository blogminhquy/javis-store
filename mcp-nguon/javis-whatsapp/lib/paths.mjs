import fs from "node:fs";
import os from "node:os";
import path from "node:path";

// One folder per WhatsApp account. Javis gives every connection its own HOME (isolate_home), so two accounts on one
// machine never share a session. JAVIS_WHATSAPP_DIR overrides it for tests.
export function baseDir() {
  return process.env.JAVIS_WHATSAPP_DIR || path.join(os.homedir(), ".javis-whatsapp");
}

export function dirs() {
  const base = baseDir();
  const d = {
    base, auth: path.join(base, "auth"), store: path.join(base, "store"), lock: path.join(base, "session.lock"),
    media: path.join(base, "store", "media"),
    // the only folder whatsapp_send_file sends from (Javis copies a file here first)
    outbox: path.join(base, "outbox"),
  };
  for (const p of [d.base, d.auth, d.store, d.outbox]) fs.mkdirSync(p, { recursive: true, mode: 0o700 });
  return d;
}

export function readJson(file, fallback) {
  try {
    return JSON.parse(fs.readFileSync(file, "utf8"));
  } catch {
    return fallback;
  }
}

// Write through a temp file and a rename, so a crash never leaves half a file. 0600: the folder holds a live
// WhatsApp session and the owner's messages.
export function writeJson(file, value) {
  const tmp = file + ".tmp";
  fs.writeFileSync(tmp, JSON.stringify(value), { mode: 0o600 });
  fs.renameSync(tmp, file);
}

// One process per session. WhatsApp keeps one socket per linked device: a second process on the same session would
// take the connection from the first, and both would miss messages. A lock left by a dead process is taken over.
export function takeLock(lockFile) {
  for (let i = 0; i < 2; i += 1) {
    try {
      const fd = fs.openSync(lockFile, "wx", 0o600);
      fs.writeSync(fd, String(process.pid));
      fs.closeSync(fd);
      const release = () => {
        try {
          if (fs.readFileSync(lockFile, "utf8").trim() === String(process.pid)) fs.unlinkSync(lockFile);
        } catch {
          // already gone
        }
      };
      process.on("exit", release);
      return { ok: true, release };
    } catch (e) {
      if (e.code !== "EEXIST") return { ok: false, error: e.message };
      let pid = 0;
      try {
        pid = Number(fs.readFileSync(lockFile, "utf8").trim()) || 0;
      } catch {
        pid = 0;
      }
      if (pid && pid !== process.pid && alive(pid)) return { ok: false, pid };
      try {
        fs.unlinkSync(lockFile);
      } catch {
        // someone else removed it first; try again
      }
    }
  }
  return { ok: false, error: "could not take the session lock" };
}

function alive(pid) {
  try {
    process.kill(pid, 0);
    return true;
  } catch (e) {
    return e.code === "EPERM";
  }
}
