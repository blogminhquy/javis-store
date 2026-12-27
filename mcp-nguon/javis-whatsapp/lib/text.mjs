// Turn one WhatsApp message into the short text a model reads. Media is never downloaded here: an image becomes
// "[image] <caption>", a voice note "[voice message 0:12]".
import { getContentType, normalizeMessageContent, proto } from "@whiskeysockets/baileys";

const withCaption = (label, caption) => (caption ? `${label} ${caption}` : label);

const duration = (s) => {
  const n = Number(s) || 0;
  return n ? ` ${Math.floor(n / 60)}:${String(n % 60).padStart(2, "0")}` : "";
};

// The id of the album a picture belongs to, or "". WhatsApp names it on the outer message or on the wrapped one.
export function albumOf(message) {
  for (const m of [message, normalizeMessageContent(message)]) {
    const a = m?.messageContextInfo?.messageAssociation;
    if (a && a.associationType === proto.MessageAssociation.AssociationType.MEDIA_ALBUM && a.parentMessageKey?.id) return a.parentMessageKey.id;
  }
  return "";
}

// Returns {type, text} for a message worth keeping, {edit} / {revoke} for a change to an earlier one, or null for
// protocol noise (receipts, key distribution, reactions).
export function describe(message) {
  const c = normalizeMessageContent(message);
  if (!c) return null;
  const type = getContentType(c);
  if (!type) return null;
  const m = c[type] || {};
  switch (type) {
    case "conversation":
      return { type: "text", text: String(c.conversation || "") };
    case "extendedTextMessage":
      return { type: "text", text: String(m.text || "") };
    case "imageMessage":
      return { type: "image", text: withCaption("[image]", m.caption) };
    case "videoMessage":
      return { type: "video", text: withCaption(m.gifPlayback ? "[gif]" : `[video${duration(m.seconds)}]`, m.caption) };
    case "audioMessage":
      return { type: m.ptt ? "voice" : "audio", text: `[${m.ptt ? "voice message" : "audio"}${duration(m.seconds)}]` };
    case "documentMessage":
      return { type: "file", text: withCaption(`[file: ${m.fileName || m.title || "document"}]`, m.caption) };
    case "documentWithCaptionMessage":
      return describe(m.message);
    case "stickerMessage":
      return { type: "sticker", text: "[sticker]" };
    case "albumMessage": {
      // the pictures follow as messages of their own, each naming this one (`albumOf`)
      const n = Number(m.expectedImageCount) || 0;
      const v = Number(m.expectedVideoCount) || 0;
      const what = [n && `${n} image${n > 1 ? "s" : ""}`, v && `${v} video${v > 1 ? "s" : ""}`].filter(Boolean).join(", ");
      return { type: "album", text: what ? `[album: ${what}]` : "[album]" };
    }
    case "locationMessage":
    case "liveLocationMessage": {
      const where = [m.name, m.address].filter(Boolean).join(", ");
      return { type: "location", text: `[location ${m.degreesLatitude},${m.degreesLongitude}${where ? " " + where : ""}]` };
    }
    case "contactMessage":
      return { type: "contact", text: `[contact: ${m.displayName || "?"}]` };
    case "contactsArrayMessage":
      return { type: "contact", text: `[contacts: ${(m.contacts || []).map((x) => x.displayName).filter(Boolean).join(", ")}]` };
    case "pollCreationMessage":
    case "pollCreationMessageV2":
    case "pollCreationMessageV3":
      return { type: "poll", text: `[poll: ${m.name || ""}] ${(m.options || []).map((o) => o.optionName).join(" / ")}`.trim() };
    case "buttonsResponseMessage":
      return { type: "text", text: String(m.selectedDisplayText || m.selectedButtonId || "") };
    case "listResponseMessage":
      return { type: "text", text: String(m.title || m.singleSelectReply?.selectedRowId || "") };
    case "templateButtonReplyMessage":
      return { type: "text", text: String(m.selectedDisplayText || m.selectedId || "") };
    case "protocolMessage": {
      // 0 = REVOKE (deleted for everyone), 14 = MESSAGE_EDIT
      if (m.type === 0 && m.key?.id) return { revoke: m.key.id };
      if (m.type === 14 && m.key?.id && m.editedMessage) {
        const edited = describe(m.editedMessage);
        if (edited && edited.text !== undefined) return { edit: m.key.id, text: edited.text };
      }
      return null;
    }
    case "reactionMessage":
    case "senderKeyDistributionMessage":
    case "messageContextInfo":
    case "keepInChatMessage":
    case "pinInChatMessage":
    case "pollUpdateMessage":
      return null;
    default:
      return { type: type.replace(/Message$/, ""), text: `[${type.replace(/Message$/, "")}]` };
  }
}
