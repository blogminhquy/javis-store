// The QR sign-in itself, shared by `javis-wechat login` (first scan, from Javis's QR screen) and the
// `wechat_relogin` tool (the same account signing in again after WeChat ended its web session).
import { WeChatError } from "./web.mjs";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const QR_LIFE_MS = 4 * 60 * 1000;   // WeChat lets a QR code live about five minutes; ask for a new one before that
const SCANNED_WAIT_MS = 2 * 60 * 1000;   // tapping Log in takes seconds; past this the phone was turned away

// A scan that never turns into a confirmed sign-in. When WeChat will not let an account sign in on the web, the
// phone shows its own refusal right after the scan (in Vietnamese WeChat "Dịch vụ này chưa sử dụng được", "this
// service is not available") and no Log in button, while the web side only ever sees "scanned". That is the one
// sign this program gets, so it says what it most likely means instead of waiting silently. Kept under 500
// characters: the Javis QR screen shows that much of an error. Vietnamese first, then English (no locale here).
export const NOT_CONFIRMED =
  "Điện thoại đã quét mã nhưng WeChat không cho đăng nhập. Nếu WeChat báo \"Dịch vụ này chưa sử dụng được\" là "
  + "WeChat chặn đăng nhập web với nick này, Javis không đổi được: thử nick khác lâu năm, đã xác minh danh tính, "
  + "hoặc dùng WeChat Official Account. Chưa bấm Đăng nhập thì thử lại. / The phone scanned the code but WeChat "
  + "never confirmed the sign-in. If WeChat said this service is unavailable, it blocks web sign-in for this "
  + "account: try an older, verified account or a WeChat Official Account.";

// Shows QR codes (through `onQr(uuid)`) until one is scanned and confirmed on the phone, then trades it for the
// session, which lands in `client.s`. Throws when nobody scanned before `giveUpAt`, when a scan is not confirmed
// (NOT_CONFIRMED) or when WeChat refuses the account.
export async function signIn(client, { onQr, onScanned, giveUpAt, wanted = () => true, scannedWaitMs = SCANNED_WAIT_MS }) {
  let errors = 0;
  while (Date.now() < giveUpAt && wanted()) {
    const uuid = await client.getUuid();
    onQr(uuid);
    const qrDead = Math.min(Date.now() + QR_LIFE_MS, giveUpAt);
    let scanned = false;
    let scannedAt = 0;
    while (Date.now() < qrDead && wanted()) {
      if (scanned && Date.now() - scannedAt > scannedWaitMs) throw new WeChatError(NOT_CONFIRMED);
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
          scannedAt = Date.now();
          if (onScanned) onScanned();
        }
        await sleep(1000);
        continue;
      }
      if (r.code === 408) continue;   // nothing yet
      break;                           // 400 and anything else: this QR is dead
    }
    // Scanned but never confirmed: a new QR would only be scanned and turned away again.
    if (scanned && wanted()) throw new WeChatError(NOT_CONFIRMED);
  }
  throw new WeChatError("the QR code was not scanned in time, start again");
}
