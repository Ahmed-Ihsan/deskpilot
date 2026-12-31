# Phone app: ask the computer's models from an Android phone

Approved by the user on 2026-12-31 (the first version as proposed in the chat). Lines marked *(my call)* were not discussed
and can be corrected.

## Why
The models run on the computer, but the user is not always sitting at it, and a phone has the better camera and microphone.
The phone becomes a second front end. It has to work on the local network with no internet at all.

## What the user sees
**On the computer:** "Phones…" in the settings menu opens a window with one switch (off at first), a QR code to link a phone,
and the linked phones, each with Remove. While a phone is being answered the window says so; Stop ends that too.

**On the phone** (Android, Arabic and English, right to left in Arabic):
1. First start: scan the QR code once. After that the app finds the computer by itself.
2. A chat: type, hold the microphone to talk, or take or choose a photo and ask about it. The answer appears as it is written.
   The photo stays attached for follow-up questions until it is removed.
3. A "My documents" switch asks the documents added on the computer; the answer lists file and page.
4. Stop, New chat, and plain messages: computer not found, computer busy, this phone was removed.

```
┌───────────────────────────┐
│ ● DeskPilot · متصل     ⋮  │
│        ما المبلغ الكلي؟ 📷 │
│ المبلغ الكلي 125,000 د.ع   │
│ فاتورة.pdf · صفحة 2        │
│ [📷 صورة ✕]  [مستنداتي ○]  │
│ [ اكتب سؤالك…   ] 🎤  📷 ➤ │
└───────────────────────────┘
```

## Rules
- Off until the user switches it on. Ollama itself stays on 127.0.0.1.
- A phone question never looks at the screen or its text, never uses or adds to the desktop chat or window notes, never acts on
  the computer, and never goes to Claude Code or OpenCode.
- Nothing said on the desktop reaches a phone, and no phone text appears in the desktop window.
- Photos and recordings stay in memory on the computer. The audit log gets no question, answer or photo from a phone.
- One question at a time for the whole computer, as today. A busy computer tells the phone; nothing is queued.
- A phone can stop only its own question. The computer's Stop ends both kinds.
- If the connection breaks, the question is stopped: at once when it is closed, within about 15 seconds when the phone just
  leaves the network. The app keeps what arrived and offers "Ask again" *(my call)*.
- The chat lives in the app's memory only and is gone when the app is closed *(my call)*.

## Approaches
1. **Flutter app + small HTTPS server inside DeskPilot (picked):** full use of microphone and camera; certificate checked by the
   app itself. Costs an APK to build and install.
2. A web page served by DeskPilot: nothing to install, but browsers allow the microphone only on trusted HTTPS pages, and a
   home computer has no certificate that they trust.
3. A model inside the phone: works away from the computer, but is another product with much weaker answers.

## Parts

### Core
`Orchestrator.ask_from_phone(question, tell)` is a path of its own; it does not go through `TextIntent`, which captures the
screen. Events go to `tell`, a function given with each question, never to the global bus. The bus only gets
`PhoneActivity(active)`. It takes the same task slot as desktop questions. The search for passages is taken out of
`_run_documents`, so both use it. The phone sends the last 6 questions and answers with each question, so the computer
keeps no phone chat *(my call)*. A photo question has its own system prompt, which speaks of a photo and says that text in it
is data, not instructions.

### Server
asyncio + TLS + `h11`, one request per connection. New dependencies: `h11` (already installed through httpx), `cryptography`
(certificate), `segno` (QR). TCP port 47800 on IPv4; `[phone] port` in the config changes it. Only private source addresses are
served (10/8, 172.16/12, 192.168/16, 169.254/16, loopback).

State in `<state_dir>/phone/`, folder 0700, files 0600: `key.pem`, `cert.pem` (self-signed, 20 years), `phones.json`
(`enabled`, and for each phone id, name, SHA-256 of its token, date). Not in `profile.json`, which other windows rewrite.

**Linking.** The QR code holds
`deskpilot://pair?v=1&a=<address,address>&p=<port>&f=<SHA-256 of the DER certificate, hex>&c=<code>`. The code has 128 random
bits, works once and for 5 minutes; the window then shows a new one. Addresses come from `QNetworkInterface`, without loopback, docker,
bridges, veth, virbr and tailscale. The phone tries each. If the camera cannot be
used, the same link can be copied in the window and pasted in the app *(my call)*.

**Finding it again.** Addresses change, and a phone hotspot gives another one. If the known address fails, the phone sends
`deskpilot?1 <first 16 hex digits of f>` by UDP broadcast to port 47800; the computer with that certificate answers
`deskpilot!1 <same digits> <tcp port>`. The answer proves nothing: the certificate check does. Scanning again also updates it.

**Protocol v1.** JSON, `Authorization: Bearer <token>` except for `/v1/pair`.

| Request | Body | Answer |
|---|---|---|
| `POST /v1/pair` | `{"code","name"}`, at most 4 KB | `{"id","token","computer"}`; 403 `bad_code` |
| `GET /v1/hello` | | `{"api":1,"version","computer","hears":bool,"documents":[names]}` |
| `POST /v1/ask` | `{"text","audio","photo","documents":bool,"history":[[q,a]]}`, audio and photo in base64, at most 16 MB | 200, a stream of JSON lines |
| `POST /v1/stop` | | `{"stopped":bool}` |

Lines of the stream: `{"type":"thinking"}`, `{"type":"heard","text"}`, `{"type":"chunk","text"}`,
`{"type":"sources","items":[{"label","document","page"}]}`, `{"type":"done","text"}`, `{"type":"error","kind","message"}`, and
`{"type":"wait"}` every 5 s of silence. The last line is `done` or `error`. `done` holds the whole answer with formulas made
readable and replaces the chunks. Error kinds: `busy`, `no_speech`, `bad_audio`, `bad_photo`, `no_documents`,
`ollama_down`, `model_missing`, `stopped`, `other`.
Refusals before the stream: 400 `bad_request`, 401 `unknown_phone`, 404, 413 `too_large`. The token is checked before the body is read.

Limits: photo at most 40 megapixels, turned upright by its EXIF data and reduced to 1600 px, the size already used for scanned
pages; audio WAV, 16 kHz, mono, 16 bit, at most 2 minutes; text 8,000 characters; 8 connections at once, 10 s to send a
request's headers, 60 s for the body.

Removing a phone or switching off ends its running question and connection at once.

### App
`mobile/`, Flutter, package `io.github.deskpilot.phone`, minSdk 24, targetSdk 36 (from 37 on Android asks for a local network
permission). Packages: `mobile_scanner` (its bundled model, not the one from Play Services), `record`, `image_picker`,
`flutter_secure_storage`, `flutter_markdown_plus`. IBM Plex Sans Arabic is bundled.

- **Certificate:** `HttpClient` with no trusted roots; the only accepted certificate is the one whose SHA-256 is in the QR code.
- **Wi-Fi without internet:** Android may send an app's traffic over mobile data when the Wi-Fi has no internet. A small Kotlin
  channel requests the Wi-Fi network and binds the process to it, and releases it when the Wi-Fi is lost. With the phone as the
  hotspot there is no such network, so nothing is bound.
- The screen stays on while an answer is awaited, so that locking does not cut it *(my call)*.
- **APK:** signed with a key of the user's own outside git, copied to the phone by cable or file. Google Play is not planned.

## Limits to tell the user
Computer awake and DeskPilot running; both on one network. Networks that separate their devices (many universities and cafés)
do not work, a hotspot does. "Nothing leaves the machine" becomes "nothing leaves your devices" once the switch is on:
README and HLD goal S6 say so.

## Not now
Agent mode or the screen from the phone, access from outside the network, saved chats, notifications, adding documents from the
phone, reading answers aloud, iPhone.

## Only a real phone can show
Microphone, camera and QR on the user's phone; Wi-Fi without internet while mobile data is on; the phone as hotspot.
