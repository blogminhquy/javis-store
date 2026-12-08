// The QR sign-in itself, shared by `javis-wechat login` (first scan, from Javis's QR screen) and the
// `wechat_relogin` tool (the same account signing in again after WeChat ended its web session).
import { WeChatError } from "./web.mjs";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const QR_LIFE_MS = 4 * 60 * 1000;   // WeChat lets a QR code live about five minutes; ask for a new one before that

// Shows QR codes (through `onQr(uuid)`) until one is scanned and confirmed on the phone, then trades it for the
// session, which lands in `client.s`. Throws when nobody scanned before `giveUpAt` or WeChat refuses the account.
export async function signIn(client, { onQr, onScanned, giveUpAt, wanted = () => true }) {
  let errors = 0;
  while (Date.now() < giveUpAt && wanted()) {
    const uuid = await client.getUuid();
    onQr(uuid);
    const qrDead = Math.min(Date.now() + QR_LIFE_MS, giveUpAt);
    let scanned = false;
    while (Date.now() < qrDead && wanted()) {
      let r;
      try {
        r = await client.checkLogin(scanned);
        errors = 0;
      } catch (e) {
        if (e instanceof WeChatError) throw e;
        errors += 1;   // a dropped long poll: try again, but not forever
        if (errors > 5) throw new WeChatError(`could not reach WeChat (${e.message}). Check this machine's internet connection.`);
        await sleep(2000);
        continue;
      }
      if (r.code === 200) {
        await client.finishLogin(r.redirect);
        return;
      }
      if (r.code === 201) {
        if (!scanned) {
          scanned = true;
          if (onScanned) onScanned();
        }
        await sleep(1000);
        continue;
      }
      if (r.code === 408) continue;   // nothing yet
      break;                           // 400 and anything else: this QR is dead, show a new one
    }
  }
  throw new WeChatError("the QR code was not scanned in time, start again");
}
