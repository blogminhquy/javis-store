// `javis-whatsapp login --json`: link this machine as a WhatsApp device by QR code.
//
// Prints one JSON object per line on stdout, the sign-in protocol Javis reads (qr_login.py in Javis OS):
//   {"event":"qr","text":"<QR payload>"}      a new QR to show (WhatsApp rotates it about every 20 seconds)
//   {"event":"scanned"}                         the phone scanned it; the first sync is running
//   {"event":"login","id":"<phone>","name":"<name>"}   linked; the session is saved, the process exits 0
//   {"event":"error","message":"..."}           failed; the process exits 1
import { DisconnectReason, jidNormalizedUser } from "@whiskeysockets/baileys";
import { openSocket, statusOf } from "./connect.mjs";
import { makeLogger } from "./logger.mjs";
import { dirs, takeLock } from "./paths.mjs";
import { phoneOf, Store } from "./store.mjs";

const emit = (obj) => process.stdout.write(JSON.stringify(obj) + "\n");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const HISTORY_QUIET_MS = 6000;   // no history chunk for this long after linking: the first sync is done
const HISTORY_MAX_MS = 45000;    // never hold the sign-in longer than this for history
const GIVE_UP_MS = 10 * 60 * 1000;

function fail(message) {
  emit({ event: "error", message });
  setTimeout(() => process.exit(1), 300);
}

export async function login() {
  const d = dirs();
  const lock = takeLock(d.lock);
  if (!lock.ok) {
    fail(lock.pid ? `this WhatsApp session is already in use by process ${lock.pid}` : lock.error);
    return;
  }
  const logger = makeLogger();
  const store = new Store(d.store);
  let finished = false;
  let retries = 0;
  let lastHistory = 0;
  let qrShown = false;
  setTimeout(() => {
    if (!finished) fail("sign-in took too long, start again");
  }, GIVE_UP_MS).unref();

  const start = async () => {
    const { sock, state } = await openSocket({ authDir: d.auth, store, logger });
    sock.ev.on("messaging-history.set", () => {
      lastHistory = Date.now();
    });
    sock.ev.on("connection.update", async (u) => {
      if (finished) return;
      if (u.qr) {
        qrShown = true;
        emit({ event: "qr", text: u.qr });
      }
      if (u.connection === "open") {
        retries = 0;
        const openedAt = Date.now();
        lastHistory = lastHistory || openedAt;
        while (Date.now() - openedAt < HISTORY_MAX_MS && Date.now() - lastHistory < HISTORY_QUIET_MS) await sleep(500);
        if (finished) return;
        finished = true;
        store.flush();
        const me = sock.user || state.creds.me || {};
        const id = phoneOf(jidNormalizedUser(me.id)) || String(me.id || "");
        emit({ event: "login", id, name: me.name || me.notify || state.creds.me?.name || id });
        try {
          await sock.end(undefined);
        } catch {
          // closing a socket that is already closing
        }
        setTimeout(() => process.exit(0), 500);
        return;
      }
      if (u.connection !== "close") return;
      const code = statusOf(u.lastDisconnect);
      if (code === DisconnectReason.restartRequired) {
        // expected right after the scan: WhatsApp asks the new device to reconnect once with its fresh keys
        emit({ event: "scanned" });
        start().catch((e) => fail(`could not reconnect after the scan: ${e.message}`));
        return;
      }
      if (code === DisconnectReason.loggedOut) return fail("WhatsApp ended the session (logged out). Scan again.");
      if (code === DisconnectReason.forbidden) {
        return fail("WhatsApp refused this account (403). The number may be restricted or banned; open WhatsApp on the phone to see why.");
      }
      if (code === DisconnectReason.connectionReplaced) return fail("another device took over this session");
      // 408 means both "QR expired" and "connection lost": it is the QR only once one was shown
      if (code === DisconnectReason.timedOut && qrShown && !state.creds.registered) return fail("the QR code expired, start again");
      retries += 1;
      if (retries > 3) {
        const why = u.lastDisconnect?.error?.message;
        return fail(`could not reach WhatsApp (code ${code || "?"}${why ? ": " + why : ""}). Check this machine's internet connection.`);
      }
      await sleep(2000 * retries);
      start().catch((e) => fail(`could not reach WhatsApp: ${e.message}`));
    });
  };

  try {
    await start();
  } catch (e) {
    fail(`could not start WhatsApp: ${e.message}`);
  }
}
