// Brakes on sending. WhatsApp restricts or bans numbers that send fast, send many, or message people who never
// wrote to them. These limits keep an assistant (or a looping job) from doing that by accident. They are a floor
// of safety, not a guarantee: WhatsApp's rules are secret and change.
import path from "node:path";
import { readJson, writeJson } from "./paths.mjs";

const num = (name, fallback) => {
  const v = Number(process.env[name]);
  return Number.isFinite(v) && v >= 0 ? v : fallback;
};

export const LIMITS = {
  perMinute: num("JAVIS_WHATSAPP_MAX_PER_MINUTE", 6),
  // replies to someone who wrote in the last 24 hours (customer care from the inbox): several customers at once
  perMinuteReply: num("JAVIS_WHATSAPP_MAX_REPLIES_PER_MINUTE", 20),
  perDay: num("JAVIS_WHATSAPP_MAX_PER_DAY", 300),
  newPerDay: num("JAVIS_WHATSAPP_MAX_NEW_CHATS_PER_DAY", 5),
  minGapMs: 3000,
};

const today = () => new Date().toISOString().slice(0, 10);

export class SendBudget {
  constructor(storeDir) {
    this.file = path.join(storeDir, "limits.json");
    this.state = readJson(this.file, {});
  }

  fresh() {
    if (this.state.day !== today()) this.state = { day: today(), sent: 0, new_chats: 0, recent: [], last: 0 };
    this.state.recent = (this.state.recent || []).filter((t) => Date.now() - t < 60000);
    return this.state;
  }

  // null when the message may go, otherwise the reason it may not.
  check(isNewChat, isReply = false) {
    const s = this.fresh();
    const perMinute = isReply ? LIMITS.perMinuteReply : LIMITS.perMinute;
    if (s.recent.length >= perMinute) {
      return `sending limit: ${perMinute} messages per minute${isReply ? " for replies" : ""}. Wait a minute; sending faster is what gets numbers banned.`;
    }
    if (s.sent >= LIMITS.perDay) {
      return `sending limit: ${LIMITS.perDay} messages today. It resets at midnight UTC.`;
    }
    if (isNewChat && s.new_chats >= LIMITS.newPerDay) {
      return `limit of ${LIMITS.newPerDay} new chats per day reached. Messaging people who never wrote to this number is the main reason WhatsApp bans accounts.`;
    }
    return null;
  }

  waitMs() {
    const s = this.fresh();
    return Math.max(0, LIMITS.minGapMs - (Date.now() - (s.last || 0)));
  }

  record(isNewChat) {
    const s = this.fresh();
    s.sent += 1;
    if (isNewChat) s.new_chats += 1;
    s.recent.push(Date.now());
    s.last = Date.now();
    try {
      writeJson(this.file, s);
    } catch {
      // the limit still holds in memory for this process
    }
  }
}
