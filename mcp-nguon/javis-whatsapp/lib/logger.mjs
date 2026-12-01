// The small logger Baileys needs (its ILogger shape), writing warnings and errors to stderr only. Message contents
// never reach the log: Baileys logs protocol events, and this file drops everything below "warn" by default.
const LEVELS = { trace: 10, debug: 20, info: 30, warn: 40, error: 50, fatal: 60, silent: 100 };

export function makeLogger(level = process.env.JAVIS_WHATSAPP_LOG || "warn", bindings = {}) {
  const min = LEVELS[level] ?? LEVELS.warn;
  const write = (lvl) => (obj, msg) => {
    if ((LEVELS[lvl] ?? 0) < min) return;
    let text = typeof obj === "string" ? obj : msg || "";
    if (obj && typeof obj === "object") {
      const err = obj.err || obj.error;
      if (err && err.message) text = `${text} ${err.message}`.trim();
    }
    const tag = bindings.class ? `[${bindings.class}] ` : "";
    try {
      process.stderr.write(`javis-whatsapp ${lvl}: ${tag}${text}\n`);
    } catch {
      // stderr closed
    }
  };
  return {
    level,
    child: (extra) => makeLogger(level, { ...bindings, ...(extra || {}) }),
    trace: write("trace"),
    debug: write("debug"),
    info: write("info"),
    warn: write("warn"),
    error: write("error"),
    fatal: write("fatal"),
  };
}
