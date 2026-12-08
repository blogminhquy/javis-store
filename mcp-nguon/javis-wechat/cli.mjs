#!/usr/bin/env node
// javis-wechat: a personal WeChat account for Javis, through the UNOFFICIAL WeChat Web protocol. Not made, checked
// or allowed by Tencent. See README.md.
//
//   javis-wechat login --json   sign in by QR code (JSON lines on stdout)
//   javis-wechat mcp            MCP server on stdio over the saved session
//   javis-wechat --version
import "./lib/guard.mjs";

const [cmd] = process.argv.slice(2);

if (cmd === "--version" || cmd === "-v") {
  const { VERSION } = await import("./lib/web.mjs");
  process.stdout.write(VERSION + "\n");
} else if (cmd === "login") {
  const { login } = await import("./lib/login.mjs");
  await login();
} else if (cmd === "mcp") {
  const { serve } = await import("./lib/mcp.mjs");
  serve();
} else {
  process.stderr.write("usage: javis-wechat login --json | mcp | --version\n");
  process.exit(2);
}
