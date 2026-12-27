# javis-whatsapp

Personal WhatsApp for Javis, built for the Javis store (pack `javis.whatsapp`).

**Unofficial.** It runs on [Baileys](https://github.com/WhiskeySockets/Baileys), a community library that speaks the
WhatsApp Web protocol as a linked device. WhatsApp and Meta did not make, check or allow it, and their terms forbid
automated or bulk messaging and unofficial clients. A number used this way can be restricted or banned without
warning or appeal. For a business number, use the official WhatsApp Business Cloud API that Javis OS has built in.

## Commands

- `javis-whatsapp login --json`: links this machine as a device by QR code. JSON lines on stdout:
  `{"event":"qr","text":...}`, `{"event":"scanned"}`, `{"event":"login","id":<phone>,"name":...}`,
  `{"event":"error","message":...}`. Javis OS reads them (`server/qr_login.py`).
- `javis-whatsapp mcp`: MCP server on stdio over the saved session.

## What it touches

- Only WhatsApp: its web sockets, its media servers, and `web.whatsapp.com/sw.js` for the current web version.
- Files: `~/.javis-whatsapp/` (Javis gives each connection its own HOME). `auth/` is the live session: whoever copies
  it can read and send as the owner. `store/` keeps chats, contacts, the last 300 messages per chat and the media customers sent. All 0600.
- No message text is written to the log.

## Tools

Read: status, list chats, search chats, read a chat, download the file of a message, new messages across chats, check a number, and
`whatsapp_get_updates` (every live message numbered in order, for the inbox channel of the `javis.whatsapp` pack).
Write: mark a chat read. Danger: send one text message, send one image or file.

Sending has no cap on how many messages go out (since 1.0.1; 1.0.0 stopped at 6 a minute and 300 a day). What stays
on every message: one chat per call, at least 3 seconds between two messages, and "typing..." for 1 to 6 seconds before
each one, like a person. People who never wrote to this number need `first_contact=true`. The more a number sends, and
the more it messages strangers, the likelier WhatsApp is to ban it: start slow on a new number.

A machine that wants a cap sets one (unset, empty or 0 means none): `JAVIS_WHATSAPP_MAX_PER_MINUTE`,
`JAVIS_WHATSAPP_MAX_REPLIES_PER_MINUTE` (replies to someone who wrote in the last 24 hours), `JAVIS_WHATSAPP_MAX_PER_DAY`,
`JAVIS_WHATSAPP_MAX_NEW_CHATS_PER_DAY`. `whatsapp_status` shows the caps in force.

Files: `whatsapp_send_file` only sends from `~/.javis-whatsapp/outbox/` (Javis copies a file there first), so the model
cannot send any other file of the machine. What customers send in private chats (images, voice notes, files, up to
16 MB) is downloaded to `store/media/` (the newest 300 kept) for the inbox bot.

Everything else (groups, albums, older messages) is downloaded only when asked: `whatsapp_download_media` (since 1.1.0,
up to 50 MB a file, 30 pictures an album). For that each stored message keeps where WhatsApp holds its file and the key
that opens it, in `store/` with the same 0600; no tool ever shows them. A file WhatsApp already removed from its servers
is asked from the owner's phone, which must be online. The assistant uses `whatsapp_read_media` of the pack's plugin,
which copies the file into the brain.

## Dependencies

One: `@whiskeysockets/baileys`, pinned to an exact version. `npm-shrinkwrap.json` pins the whole tree with integrity
hashes, so every machine installs exactly what was reviewed. Baileys pulls `libsignal` (GPL-3.0) and `sharp`.

Node >= 20. Packed into `../../mcp/` by `python tools/mcp_dong_goi.py javis-whatsapp`.
