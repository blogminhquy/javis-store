# javis-wechat

Personal WeChat for Javis, built for the Javis store (pack `javis.wechat`).

**Unofficial.** It speaks the WeChat Web protocol (the one behind wx.qq.com and web.wechat.com), signing in the way
WeChat's own desktop client for UOS does. Tencent did not make, check or allow it, and WeChat's terms forbid automated
messaging and unofficial clients. An account used this way can be limited, logged out of the web for good, or banned
without warning or appeal. WeChat also refuses web sign-in outright for many accounts (new ones, ones without
real-name verification, ones it has flagged). For a business, use a WeChat Official Account, which Javis OS has built
in.

A refusal often happens on the phone, right after the scan: WeChat shows its own message (in Vietnamese WeChat "Dịch
vụ này chưa sử dụng được") and no Log in button, and the web side only sees "scanned". `login` then stops with an
error saying so (a scan not confirmed within two minutes, or a scanned QR that expires), instead of waiting for the
time-out.

## Commands

- `javis-wechat login --json`: signs in by QR code. JSON lines on stdout: `{"event":"qr","text":...}`,
  `{"event":"scanned"}`, `{"event":"login","id":<uin>,"name":...}`, `{"event":"error","message":...}`.
  Javis OS reads them (`server/qr_login.py`).
- `javis-wechat mcp`: MCP server on stdio over the saved session.

## What it touches

- Only WeChat's own web hosts: `wx.qq.com`, `wx2.qq.com`, `wx8.qq.com`, `web.wechat.com`, `web2.wechat.com` and their
  `login.`, `file.` and `webpush.` hosts, over https. Any other host is refused in code (`HOST_OK` in `lib/web.mjs`),
  redirects are never followed, and cookies never leave those hosts.
- Files: `~/.javis-wechat/` (Javis gives each connection its own HOME). `auth/session.json` is the live session:
  whoever copies it can read and send as the owner. `store/` keeps chats, the last 300 messages per chat and the media
  customers sent. All 0600.
- No message text is written to the log.

## Tools

Read: status, list chats, search chats and contacts, read a chat, new messages across chats, and `wechat_get_updates`
(every live message numbered in order, for the inbox channel of the `javis.wechat` pack).
Write: mark a chat read, and `wechat_relogin` (a new QR code for the SAME account after WeChat ended the session).
Danger: send one text message, send one image or file.

Sending has brakes: 6 messages a minute (15 for replies to someone who wrote in the last 24 hours), 200 a day, 5 new
chats a day (people who have not written since sign-in need `first_contact=true`), at least 3 seconds between
messages. Override with `JAVIS_WECHAT_MAX_PER_MINUTE`, `JAVIS_WECHAT_MAX_REPLIES_PER_MINUTE`,
`JAVIS_WECHAT_MAX_PER_DAY`, `JAVIS_WECHAT_MAX_NEW_CHATS_PER_DAY`.

Files: `wechat_send_file` only sends from `~/.javis-wechat/outbox/` (Javis copies a file there first), so the model
cannot send any other file of the machine. What customers send in private chats (images, voice notes, videos, files,
up to 16 MB) is downloaded to `store/media/` (the newest 300 kept) for the inbox bot.

## Chat ids

WeChat Web gives every contact a new id at each sign-in and never shows the real WeChat ID. So a chat id here is
derived from what stays the same: the remark name you gave the contact, else nickname plus the profile's sex and
region (`wx_...`, groups `room_...`). Two contacts that look exactly alike get ids that only last until the next
sign-in (`wx_tmp_...`), so a message can never reach the wrong one of them. Give look-alikes a remark name in WeChat
to make their chats last. A contact who changes nickname (and has no remark) starts a new chat.

## Limits of the web protocol

- No history from before the sign-in, and nothing that arrived while the session was down.
- WeChat ends web sessions when it likes (often after days, sometimes hours), and at once when the owner signs in to
  another web or desktop WeChat. `wechat_relogin` signs the same account in again without losing the chats.
- Friend requests are shown, never accepted. Payments, red packets and mini programs are shown as a label only.

## Dependencies

None. Node >= 20 only (its built-in `fetch`, `FormData` and `crypto`). The protocol was written from reading
[wechat4u](https://github.com/nodeWechat/wechat4u) (MIT), whose sign-in constants this uses.

Tests: `node test/tools.test.mjs` runs everything against a stand-in for WeChat's hosts on 127.0.0.1
(`test/fake-wechat.mjs`); no account and no network needed. Packed into `../../mcp/` by
`python tools/mcp_dong_goi.py javis-wechat`.
