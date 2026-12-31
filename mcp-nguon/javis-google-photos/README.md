# javis-google-photos

Google Photos for Javis, built for the Javis store (pack `javis.google-photos`). It uses Google's official
[Photos Picker API](https://developers.google.com/photos/picker/guides/get-started-picker).

Since March 31, 2025 no outside app can read a whole Google Photos library: Google removed the `photoslibrary.readonly`
permission ([Updates to the Google Photos APIs](https://developers.google.com/photos/support/updates)). For photos that are
already there, the owner opens a Google page, picks them, and the app receives those items only. This server is that flow.

## Tools

- `photos_status` (read): which Google account is signed in, and whether the picker works.
- `photos_pick_start` (read): opens a picking session and returns the link for the owner. Optional `max_items`, 1 to 2000.
- `photos_pick_wait` (read): answers within about 45 seconds with what was picked, or `finished: false`.
- `photos_pick_save` (write): saves the picked files into a folder. `items` picks some of them, `max_px` shrinks photos,
  `original` keeps the file as it is in Google Photos.

## What it does not do

It cannot browse or search the library, and it cannot upload, change, share or delete anything in Google Photos. The one
permission it asks for, `photospicker.mediaitems.readonly`, allows none of that.

## Saving

- An iPhone HEIC photo, a RAW or a TIFF is asked for as a JPEG in full size, because browsers and chat apps do not show the
  original. JPEG, PNG, WebP and GIF are saved as they are. Videos are Google's MP4 version.
- Google removes the place from the file. The other EXIF data stays when the file is saved as it is.
- A file is written only when its first bytes are a photo or a video, under a cleaned name (no spaces or brackets), never over an existing file.
- Four downloads at a time. A call answers after 80 seconds at the latest and the downloads go on; calling again with the
  same arguments returns the rest.
- After everything in a session was saved, the session is closed, as Google asks.

## Where data goes

- `oauth2.googleapis.com`: client id, client secret and refresh token, for an access token.
- `photospicker.googleapis.com` and `*.googleusercontent.com`: the access token. No other host ever gets it.
- Log: one line with the version. Secrets are cut out of every message returned to the model.
- The state folder holds the ids of the last open sessions, their dates and limit. No photo names, addresses or tokens.

## Settings

Javis fills these in after the Google sign-in (connector fields `oauth_env` and `cred_dir`):

- `GOOGLE_PHOTOS_CLIENT_ID`, `GOOGLE_PHOTOS_CLIENT_SECRET`, `GOOGLE_PHOTOS_REFRESH_TOKEN`
- `GOOGLE_PHOTOS_STATE_DIR`: this connection's own folder

## Test

    python tests/javis.google-photos/test_google_photos_mcp.py

Runs the packed file against a fake Google on 127.0.0.1. It does not replace a run with a real Google account.
