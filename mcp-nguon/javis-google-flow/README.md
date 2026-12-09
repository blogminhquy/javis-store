# javis-google-flow

Google Flow (flow.google.com) for Javis, built for the Javis store (pack `javis.google-flow`).

**Unofficial.** Google publishes no API for Flow. This server sends the same private `batchexecute` calls the Flow web
app sends, signed in with the cookies the owner pasted into the connection. Google did not make, check or allow it,
its terms may forbid automated use, and a Flow release can change the wire format at any time. An account used this
way can be asked to verify, or be restricted. Use a spare Google account, not the main one.

## What it does

Read: sign-in check and credit balance, model catalog, project list, one project, the media in a project, the state
of one video or image, wait for a render to finish.
Write: create a project, rename a project, download a finished video or image to a file, restore from Flow's Trash.
Danger: move a media item to Flow's Trash, delete a project (permanent, and it must be named by its exact title).

## What it does not do

It does not start a generation, upload a file or export 1080p. Flow's page attaches a reCAPTCHA token to those calls,
and this server neither runs nor imitates reCAPTCHA. A video or image is made in the Flow page itself; this server
then sees it in `flow_media_list`, waits with `flow_media_wait` and saves it with `flow_media_download`.

## What it touches

- Network: `https://flow.google.com` with the cookies (the app shell, then `batchexecute`), and Google's media hosts
  (`flow-content.google`, `*.googleusercontent.com`, `storage.googleapis.com`) with **no** cookie, for downloads.
  Nothing else. Redirects are not followed with cookies.
- Calls: only the ids on the allow-list at the top of `index.js`.
- Files: downloads go to `save_dir`, else `GOOGLE_FLOW_DOWNLOAD_DIR`, else `~/google-flow`. A download is checked by
  its first bytes and kept only when it is an mp4, jpg, png, webp or gif.
- Log: one line with the version. Cookies, the page token and signed URLs are never written anywhere and are cut out
  of every message returned to the model.

## Settings

- `GOOGLE_FLOW_COOKIES` (required): the cookies of flow.google.com while signed in. A Cookie-Editor JSON export, a
  Playwright `storage_state`, a Netscape `cookies.txt` or a `name=value; ...` string. Cookies of other sites in the
  paste are ignored.
- `GOOGLE_FLOW_USER_AGENT` (optional): the User-Agent of the browser the cookies came from.
- `GOOGLE_FLOW_DOWNLOAD_DIR` (optional): default folder for downloads.

## Pace

One call at a time, at least 0.4 seconds apart. On HTTP 429 or 503 it stops calling for the time Flow asks (60
seconds when Flow names none). A write whose reply is lost is never repeated by the server: the error tells the model
to read the state first.

## Credit

The request frames and reply shapes follow the measurements published by the MIT-licensed
[gflow-cli](https://github.com/ffroliva/gflow-cli) project (`docs/FLOW_WIRE_RPCS.md` and its spikes). No code was
copied. The decision to leave every reCAPTCHA-carrying call out matches
[flow-mcp](https://github.com/GTAI-1/flow-mcp), which drives the real page for those instead.

## Test

    python tests/javis.google-flow/test_google_flow_mcp.py

Runs the packed file against a fake Flow on 127.0.0.1. It has not been a substitute for a run against a real
account: after any Flow release, `flow_status` and `flow_media_list` are the first things to check.
