// `javis-wechat login --json`: sign a personal WeChat account in by QR code, through WeChat Web.
//
// Prints one JSON object per line on stdout, the sign-in protocol Javis reads (qr_login.py in Javis OS):
//   {"event":"qr","text":"<QR payload>"}      a QR to show (a new one replaces it when it expires)
//   {"event":"scanned"}                         the phone scanned it; waiting for the tap on Confirm
//   {"event":"login","id":"<uin>","name":"<nickname>"}   signed in; the session is saved, the process exits 0
//   {"event":"error","message":"..."}           failed; the process exits 1
import { dirs, takeLock, writeJson } from "./paths.mjs";
import { signIn } from "./signin.mjs";
import { plain } from "./text.mjs";
import { qrText, WebClient } from "./web.mjs";

const emit = (obj) => process.stdout.write(JSON.stringify(obj) + "\n");
const GIVE_UP_MS = 9 * 60 * 1000;

function fail(message) {
  emit({ event: "error", message });
  setTimeout(() => process.exit(1), 300);
}

export async function login() {
  const d = dirs();
  const lock = takeLock(d.lock);
  if (!lock.ok) {
    fail(lock.pid ? `this WeChat session is already in use by process ${lock.pid}` : lock.error);
    return;
  }
  const client = new WebClient();
  try {
    await signIn(client, {
      onQr: (uuid) => emit({ event: "qr", text: qrText(uuid) }),
      onScanned: () => emit({ event: "scanned" }),
      giveUpAt: Date.now() + GIVE_UP_MS,
    });
    await client.init();
    client.s.saved_at = Date.now();
    writeJson(d.session, client.s);
    const uin = String(client.s.uin);
    emit({ event: "login", id: uin, name: plain(client.s.user && client.s.user.NickName).trim() || uin });
    setTimeout(() => process.exit(0), 300);
  } catch (e) {
    fail(e && e.message ? e.message : String(e));
  }
}
