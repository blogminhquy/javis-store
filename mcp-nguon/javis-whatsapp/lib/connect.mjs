// Open one WhatsApp Web socket on the saved session and feed every chat, contact and message into the store.
import makeWASocket, {
  DEFAULT_CONNECTION_CONFIG,
  fetchLatestWaWebVersion,
  isJidGroup,
  makeCacheableSignalKeyStore,
  useMultiFileAuthState,
} from "@whiskeysockets/baileys";
import { download, mediaOf } from "./media.mjs";

export const VERSION = "1.0.1";

// What the phone lists under Linked devices. A name the owner recognises, so they can find it and log it out.
const BROWSER = ["Javis", "Chrome", VERSION];

let cachedVersion = null;

// WhatsApp refuses clients that report an old web version. Ask web.whatsapp.com itself (the only host this tool
// talks to besides WhatsApp's own sockets and media servers); fall back to the version Baileys ships with.
async function waVersion() {
  if (cachedVersion) return cachedVersion;
  try {
    const r = await fetchLatestWaWebVersion({ signal: AbortSignal.timeout(8000) });
    cachedVersion = r && Array.isArray(r.version) ? r.version : DEFAULT_CONNECTION_CONFIG.version;
  } catch {
    cachedVersion = DEFAULT_CONNECTION_CONFIG.version;
  }
  return cachedVersion;
}

export const statusOf = (lastDisconnect) => lastDisconnect?.error?.output?.statusCode || 0;

export const signedIn = (state) => !!(state && state.creds && (state.creds.registered || state.creds.me));

// `needSession`: do not open a socket at all when nothing is signed in (a socket without a session would start a
// fresh QR pairing). Returns {sock: null, state} then.
export async function openSocket({ authDir, store, logger, sent, needSession = false, mediaDir = "" }) {
  const { state, saveCreds } = await useMultiFileAuthState(authDir);
  if (needSession && !signedIn(state)) return { sock: null, state };
  const sock = makeWASocket({
    version: await waVersion(),
    auth: { creds: state.creds, keys: makeCacheableSignalKeyStore(state.keys, logger) },
    logger,
    browser: BROWSER,
    // Not "online": while a linked device shows online, WhatsApp stops push notifications on the owner's phone.
    markOnlineOnConnect: false,
    syncFullHistory: false,
    generateHighQualityLinkPreview: false,
    // Message retries ask for the plain text of a message this device sent; only those are kept, in memory.
    getMessage: async (key) => (sent && key && key.id ? sent.get(key.id) : undefined),
  });
  sock.ev.on("creds.update", saveCreds);
  if (store) {
    sock.ev.on("messaging-history.set", ({ chats, contacts, messages, lidPnMappings }) => {
      store.addLidMappings(lidPnMappings);
      store.upsertContacts(contacts);
      store.upsertChats(chats);
      for (const m of messages || []) store.add(m, false);
    });
    sock.ev.on("lid-mapping.update", (m) => store.addLidMappings([m]));
    sock.ev.on("contacts.upsert", (list) => store.upsertContacts(list));
    sock.ev.on("contacts.update", (list) => store.upsertContacts(list));
    sock.ev.on("chats.upsert", (list) => store.upsertChats(list));
    sock.ev.on("chats.update", (list) => store.upsertChats(list));
    sock.ev.on("groups.upsert", (list) => store.setGroupNames(Object.fromEntries((list || []).map((g) => [g.id, g]))));
    sock.ev.on("groups.update", (list) => store.setGroupNames(Object.fromEntries((list || []).filter((g) => g.id).map((g) => [g.id, g]))));
    sock.ev.on("messages.upsert", ({ messages, type }) => {
      for (const m of messages || []) {
        const got = store.add(m, type === "notify" ? "notify" : "append");
        // What a customer sends in a private chat (image, voice note, file) is downloaded so the inbox bot can use
        // it. Until the download ends, `media_pending` holds the event back from `whatsapp_get_updates`.
        if (got && mediaDir && type === "notify" && !got.rec.from_me && !isJidGroup(got.chat) && mediaOf(m.message)) {
          got.rec.media_pending = Date.now();
          download(m, mediaDir, sock, logger)
            .then((file) => {
              if (file) got.rec.media = file;
            })
            .catch((e) => logger.warn(`media download failed: ${e.message}`))
            .finally(() => {
              delete got.rec.media_pending;
              store.markDirty(got.chat);
            });
        }
      }
    });
    sock.ev.on("messages.update", (updates) => {
      // an edit can also arrive as an update carrying the new message
      for (const u of updates || []) if (u && u.key && u.update && u.update.message) store.add({ key: u.key, message: u.update.message }, false);
    });
  }
  return { sock, state };
}
