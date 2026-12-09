// Sending pace, and optional caps. WhatsApp restricts or bans numbers that send fast, send many, or message people
// who never wrote to them, but since 1.0.1 the CLI sets NO cap on how many messages go out: how much to send is the
// owner's call, and the pack's warnings say what it risks. What stays on every send is pacing (at least MIN_GAP_MS
// between two messages, and "typing..." before each one, in mcp.mjs).
//
// A machine that wants a cap sets it through the environment; unset, empty or 0 means no cap:
//   JAVIS_WHATSAPP_MAX_PER_MINUTE           messages a minute (not counting replies, below)
//   JAVIS_WHATSAPP_MAX_REPLIES_PER_MINUTE   replies a minute to someone who wrote in the last 24 hours
//   JAVIS_WHATSAPP_MAX_PER_DAY              messages a day (UTC)
//   JAVIS_WHATSAPP_MAX_NEW_CHATS_PER_DAY    people who never wrote to this number, a day
import path from "node:path";
import { readJson, writeJson } from "./paths.mjs";

// A positive whole number from the environment, or 0 for "no cap".
const cap = (name) => {
  const v = Number(process.env[name]);
  return Number.isFinite(v) && v >= 1 ? Math.floor(v) : 0;
};

export const MIN_GAP_MS = 3000;

export const LIMITS = {
  perMinute: cap("JAVIS_WHATSAPP_MAX_PER_MINUTE"),
  perMinuteReply: cap("JAVIS_WHATSAPP_MAX_REPLIES_PER_MINUTE"),
  perDay: cap("JAVIS_WHATSAPP_MAX_PER_DAY"),
  newPerDay: cap("JAVIS_WHATSAPP_MAX_NEW_CHATS_PER_DAY"),
  minGapMs: MIN_GAP_MS,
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

  // null when the message may go, otherwise the reason it may not. Only caps the owner set can say no.
  check(isNewChat, isReply = false) {
    const s = this.fresh();
    const perMinute = isReply ? LIMITS.perMinuteReply : LIMITS.perMinute;
    if (perMinute && s.recent.length >= perMinute) {
      return `sending limit set on this machine: ${perMinute} messages per minute${isReply ? " for replies" : ""}. Wait a minute.`;
    }
    if (LIMITS.perDay && s.sent >= LIMITS.perDay) {
      return `sending limit set on this machine: ${LIMITS.perDay} messages today. It resets at midnight UTC.`;
    }
    if (isNewChat && LIMITS.newPerDay && s.new_chats >= LIMITS.newPerDay) {
      return `limit set on this machine: ${LIMITS.newPerDay} new chats per day reached.`;
    }
    return null;
  }

  waitMs() {
    const s = this.fresh();
    return Math.max(0, MIN_GAP_MS - (Date.now() - (s.last || 0)));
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
      // the count still holds in memory for this process
    }
  }
}
