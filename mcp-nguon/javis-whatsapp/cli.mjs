#!/usr/bin/env node
// javis-whatsapp: a personal WhatsApp account for Javis, through the UNOFFICIAL Baileys library (it speaks the
// WhatsApp Web protocol as a linked device). Not made, checked or allowed by WhatsApp or Meta. See README.md.
//
//   javis-whatsapp login --json   link this machine by QR code (JSON lines on stdout)
//   javis-whatsapp mcp            MCP server on stdio over the saved session
//   javis-whatsapp --version
import "./lib/guard.mjs";

const [cmd] = process.argv.slice(2);

if (cmd === "--version" || cmd === "-v") {
  const { VERSION } = await import("./lib/connect.mjs");
  process.stdout.write(VERSION + "\n");
} else if (cmd === "login") {
  const { login } = await import("./lib/login.mjs");
  await login();
} else if (cmd === "mcp") {
  const { serve } = await import("./lib/mcp.mjs");
  serve();
} else {
  process.stderr.write("usage: javis-whatsapp login --json | mcp | --version\n");
  process.exit(2);
}
