// Imported FIRST by cli.mjs, for its side effect.
//
// stdout is a protocol channel in both modes: JSON lines for the QR sign-in, JSON-RPC for the MCP server. The
// libraries underneath print with console.log (libsignal logs every session it closes), and one stray line there
// breaks the client that reads stdout. Everything console.* writes goes to stderr; the protocol writes to
// process.stdout directly.
import { format } from "node:util";

const toStderr = (...args) => {
  try {
    process.stderr.write(format(...args) + "\n");
  } catch {
    // stderr closed: nothing useful left to do with a log line
  }
};
for (const name of ["log", "info", "debug", "warn", "trace"]) console[name] = toStderr;
