# Phone as Microphone — over the internet (Track 5)

**Status:** architecture + PC-side prototype, verified on this VM.
**Scope:** the user's Android phone works as the Windows PC's microphone
over the **internet** — phone on mobile data + PC on its own network,
**no same-WiFi requirement**. One code path serves LAN and mobile data.
**Out of scope here:** the transcription engine and typing at the cursor
(parallel tracks build those) and the Android app itself (no Android SDK
on this VM — §9 is a build-ready spec, not built code).

**Bottom line:** the design is WebRTC (Opus audio) with Cloudflare TURN
as the free relay and self-hosted coturn on his existing VPS as fallback,
QR pairing, and a pairing-code-gated signaling server on the same VPS.
The prototype in this folder proves the PC-side audio ingest contract:
a PCM16 16 kHz stream arriving over a socket lands sample-for-sample
intact (§7 — byte-identical SHA-256, 465,176 / 465,176 samples).

---

## 1. Architecture at a glance

```
Android phone (mobile data)                Windows PC
┌─────────────────────────┐                ┌─────────────────────────┐
│ Mic → AudioRecord       │   Opus 20 ms   │ WebRTC peer (aiortc)  │
│ (VOICE_RECOGNITION,     │   frames over  │  → Opus decode        │
│  16 kHz mono PCM16)     │   DTLS-SRTP    │  → PCM16 16 kHz       │
│ → Opus encoder          │ ─────────────► │  → engine ring buffer │
│ → WebRTC peer           │                │  → transcribe → type  │
│                         │                └─────────────────────────┘
│  QR scan ──► signaling (wss, on VPS) ◄── PC shows QR code
│  SDP + ICE via signaling; media via TURN (never via signaling)
└─────────────────────────┘
                    ▲                    ▲
                    │ TURN relay         │
              ┌─────┴────────────────────┴─────┐
              │ Cloudflare TURN (free tier,   │
              │ 1,000 GB/month) — primary     │
              │ coturn on existing VPS —       │
              │ fallback, same credentials API │
              └────────────────────────────────┘
```

One code path for LAN and mobile data: the phone **always** connects
through the signaling server + TURN relay. On LAN the ICE negotiation
usually finds a direct host/srflx path and the relay carries nothing;
on mobile data (carrier-grade NAT, no inbound ports) the TURN relay
carries the media. No separate "LAN mode" exists to maintain or to
break — the network decides, the code does not.

Why WebRTC instead of a plain WebSocket audio stream: NAT traversal.
A phone on mobile data sits behind carrier-grade NAT — the PC cannot
open a socket to it, and a plain TCP/WebSocket connection from phone to
PC only works if the PC has a public port (it does not, behind home
NAT). WebRTC + TURN solves exactly this: both sides make *outbound*
connections to the relay, which forwards between them. The prototype
in this folder uses a WebSocket only to validate the audio ingest
contract on the PC (§7); it is not the production transport.

## 2. Signaling — what server, free options

Signaling carries only tiny JSON messages (SDP offer/answer, ICE
candidates, pairing hello). It never sees audio. Requirements: a
WebSocket endpoint reachable from both phone and PC, TLS, and the
pairing-code check (§6). Options, all $0:

| Option | Cost | Notes |
|---|---|---|
| **A. Tiny WebSocket server on his existing VPS (RECOMMENDED for v1)** | $0 extra | Python `asyncio` + `websockets`, behind Caddy/nginx with Let's Encrypt for `wss://`. Same box that already runs coturn (§3). No new account, no third-party dependency, full control of pairing logic. ~100 lines — the prototype's handshake is the starting point. |
| B. Cloudflare Workers + Durable Objects | $0 (free: 100k req/day) | No server to maintain. But Durable Object WebSocket hibernation + session routing adds complexity for a single-user app; keep as an option if the VPS ever goes away. |
| C. Firebase Realtime Database (free tier) | $0 | Works, but adds a Google account dependency and a JSON-polling signaling style that is clumsier than a real WebSocket. Not recommended. |

**Decision for v1: option A.** The VPS already exists, already needs
coturn, and the signaling server is the same process family as the
relay prototype. If the VPS is down, nothing pairs — acceptable for v1
(the phone mic is a convenience input, not the only input; the PC's
own mic still works).

Signaling protocol (v1, JSON over `wss://`):
- PC → signaling: `{"type":"register","session_id":"…","pairing_code":"123456","ice_servers":[…]}`
  — `ice_servers` is optional but load-bearing: the PC's fresh
  Cloudflare TURN entry, sent so the server can hand it to the phone
  (see §3 and §14 — before 2026-11-28 the server dropped it and the
  phone got no TURN at all).
- Phone → signaling: `{"type":"join","session_id":"…","pairing_code":"123456"}`
  — on success the server replies `{"type":"joined","session_id":"…",
  "iceServers":[<PC-provided entries first, verbatim>,
  <server-minted coturn turn: UDP>, <server-minted coturn turns: TCP>]}`
  and the phone builds its `PeerConnection` from that list. If the
  server has no `TURN_SECRET` and the PC sent nothing, `iceServers`
  is `[]` and the server logs a warning — the call will fail on
  mobile data (see the table in §3).
- Signaling verifies code + session, then forwards `sdp` / `ice`
  messages between the two sockets, and nothing else.
- Sessions expire 10 minutes after creation; a code is single-use.

## 3. TURN / relay — free, with fallback

Media relay is the only part that moves real bandwidth, so the free
tier matters. Two relays, same credential scheme, tried in order:

1. **Primary — Cloudflare TURN (free tier: 1,000 GB/month relayed).**
   Cloudflare's TURN service (part of Cloudflare Calls) offers a free
   tier of 1,000 GB/month of relayed data. At this app's data rate
   (§8, ~11 MB/hour) that is roughly **90,000 hours of dictation per
   month** — effectively unlimited for one user. Setup is a Cloudflare
   dashboard token; no server to run.
2. **Fallback — self-hosted coturn on his existing VPS.** `coturn` is
   free, open-source, and a standard package (`apt install coturn`).
   Runs on UDP 3478 (+ TLS 5349). Used when Cloudflare TURN is
   unreachable or its free tier ever changes. The VPS's bandwidth is
   the only limit, and at ~11 MB/hour it is negligible.

Both relays are configured in the same `iceServers` list; WebRTC tries
them in order, so fallback is automatic with no user action. TURN
credentials are **time-limited** (§5) — neither relay is an open relay.

**How the phone actually receives that list (the chain — §14):**
the phone never reads `config.json` and never talks to Cloudflare or
coturn directly for credentials. At pairing time (1) the PC app
fetches a fresh Cloudflare TURN pair and sends it in its signaling
`register` message as `ice_servers`; (2) the signaling server
forwards those entries verbatim to the phone in its `joined` reply
and appends two coturn entries it mints itself per join from
`TURN_SECRET` (one shared 1-hour credential: `turn:` UDP, then
`turns:` TCP); (3) the phone builds its `PeerConnection` from that
one combined list. If any link in that chain is missing, the phone
still pairs — it just cannot traverse NAT, and the failure looks
like "joined, then nothing".

**What happens on each restrictive network (read this before
promising "works on any network"):**

| Network | What the phone gets | Result |
|---|---|---|
| Home/office Wi-Fi, UDP open | Full list; direct host/srflx usually wins, TURN idle | Works |
| Mobile data, carrier-grade NAT, UDP open | Full list; TURN relay carries the media | Works — this is the case the §14 fix unblocks |
| Any network, UDP blocked (some workplaces, some carriers) | Full list; UDP TURN fails, `turns:…:5349?transport=tcp` carries it | Works via TCP TURN |
| Mobile data, carrier NAT, **no TURN at all** (no Cloudflare creds sent + no `TURN_SECRET` on the server → empty `iceServers`) | Nothing — host/srflx-only `PeerConnection` | **Fails.** Nothing can fix this except a TURN server; there is no NAT-traversal trick left |
| Both TURNs down / unreachable | Full list, but every relay allocation fails | LAN-only: host/srflx may still connect on the same Wi-Fi; mobile data fails |
| Signaling down | No `joined` at all | Nothing pairs — acceptable for v1 (§2) |

## 4. Audio path — Opus → PCM16 16 kHz → engine

```
Phone mic ──► AudioRecord (16 kHz, mono, PCM16) ──► Opus encoder
(20 ms frames, 24 kbps) ──► WebRTC / DTLS-SRTP ──► TURN ──► PC
──► aiortc WebRTC peer ──► Opus decoder ──► PCM16 16 kHz mono
──► ring buffer ──► transcription engine (parallel track)
──► typed text at cursor (parallel track)
```

- **Capture:** `AudioRecord` with `VOICE_RECOGNITION` source, 16,000 Hz,
  mono, PCM16. `VOICE_RECOGNITION` is tuned for speech (not music) and
  is the right source for a dictation mic.
- **Encode on phone:** Opus, 16 kHz, mono, 20 ms frames, ~24 kbps.
  Opus at 16 kHz is wideband speech — the same rate the transcription
  models are trained on.
- **Transport:** WebRTC audio track (Opus is WebRTC's mandatory codec,
  so no custom packetisation is needed).
- **Decode on PC:** the WebRTC stack decodes Opus to PCM16 16 kHz.
  In Python, `aiortc` (pure Python + `av`, free, MIT) is the v1 choice:
  it gives a `MediaStreamTrack` whose `recv()` yields decoded PCM16
  frames directly — no separate Opus decoder to wire.
- **Engine handoff:** decoded frames are appended to a ring buffer
  (e.g. 5 s, lock-free queue). The engine reads 20 ms frames from the
  buffer exactly as if they came from a local mic. **This is the
  contract the prototype validates** (§7): framed PCM16 16 kHz audio
  arriving over a socket, in order, intact.
- **Latency budget (typical):** Opus lookahead ~26 ms + packetisation
  20 ms + network 50–150 ms + jitter buffer 40–80 ms + decode ~5 ms
  ≈ **150–300 ms** mouth-to-engine. Fine for dictation; nobody
  notices 300 ms when the words appear as they speak.

Why Opus and not raw PCM over the socket: raw PCM16 at 16 kHz mono
is 256 kbps = **115 MB/hour** — ten times the data, and it still
needs NAT traversal. Opus is the difference between "works on mobile
data" and "eats the data plan". The prototype streams raw PCM only
because it runs over localhost, where bandwidth is free and the point
is to prove sample integrity, not efficiency.

## 5. QR pairing flow

1. User opens the PC app → **"Use phone as microphone"** → the app
   creates a session: `session_id` (UUID), `pairing_code` (6 digits),
   expiry 10 minutes. It registers with the signaling server.
2. The PC app shows a QR code encoding this JSON (no sensitive data
   beyond the single-use code):
   `{"v":1,"s":"wss://signal.example.com","i":"<session_id>","c":"123456"}`
3. User opens the companion app on the phone → **"Scan to pair"** →
   camera reads the QR → phone connects to the signaling server and
   sends `join` with the session id + code.
4. Signaling verifies code + expiry. On success it forwards SDP/ICE
   between phone and PC; on failure (wrong code, expired, 5 failed
   attempts) it closes the socket and the session locks.
5. WebRTC peer connection establishes via TURN; the phone shows
   "Connected — speak now", the PC shows the phone as its active mic.
6. User taps the mic button (or just speaks — see §9). Audio flows.
   Either side can end the session; ending deletes the session and
   the code can never be reused.

Re-pairing is one scan — no accounts, no passwords, no Bluetooth
pairing dance, no typing codes by hand.

## 6. Security model

- **No open relay, ever.** TURN access uses the TURN REST API scheme:
  username = expiry timestamp, password = HMAC-SHA1(shared secret,
  username). Credentials are minted per session by the PC app /
  signaling server, valid for ~1 hour, and useless after expiry.
  `coturn` supports this natively (`static-auth-secret`); Cloudflare
  TURN issues equivalent short-lived credentials from its dashboard API.
- **Pairing code gates everything.** Signaling will not forward a
  single SDP message without the correct 6-digit code for a live
  session. Codes are single-use, 10-minute expiry, 5-strike lockout.
  Guessing a live code in its window is 5 tries in 1,000,000.
- **Media is encrypted end-to-end.** WebRTC media is DTLS-SRTP: the
  TURN relay forwards encrypted packets it cannot decrypt. Cloudflare
  or anyone on the path sees ciphertext + packet sizes, never audio.
- **No audio is stored server-side.** The signaling server and the TURN
  relay forward and forget. The only recording is the one the user
  makes on their own PC (the engine's working audio), same as a local
  mic.
- **No inbound ports on the PC.** Both sides make outbound connections
  only — nothing to port-forward, nothing listening on the home network.
- **Prototype note:** `relay_server.py` binds `127.0.0.1` by default and
  requires `--code` (or `PHONE_MIC_CODE`). The default `000000` is a
  local-dev convenience only and is warned about on startup. Never run
  the prototype on `0.0.0.0` with the default code.

## 7. Data-use estimate

Opus 16 kHz mono at 24 kbps:

| Rate | Bytes/s | Per hour | Notes |
|---|---|---|---|
| 16 kbps | 2.0 KB | **7.2 MB** | lowest usable speech quality |
| **24 kbps** | **3.0 KB** | **~10.8 MB** | **v1 default** |
| 32 kbps | 4.0 KB | 14.4 MB | higher quality, still cheap |

Add ~10–15% for SRTP/UDP/IP + ICE overhead → **~11–12 MB/hour at the
24 kbps default**. That is the "~11 MB/hour" figure: one hour of
dictation costs about the same as loading a few web pages. A 1 GB
mobile-data allowance covers ~90 hours of dictation. Against the
Cloudflare TURN free tier (1,000 GB/month), one user would need to
dictate ~90,000 hours/month to hit the cap.

For comparison, the raw PCM16 the prototype streams over localhost
would be 256 kbps = **115 MB/hour** — this is why the production path
is Opus, and why the prototype's PCM stream is a localhost-only
ingest test, never a mobile-data transport.

## 8. PC-side integration (for the parallel tracks)

- **Transport (production):** `aiortc` `RTCPeerConnection` in the PC
  app. `iceServers` = Cloudflare TURN (sent in `register`, §2), then
  coturn-on-VPS (appended by the server per join, §3). On
  `track` event, take the audio `MediaStreamTrack`.
- **Decode:** `aiortc` yields decoded PCM16 16 kHz frames (20 ms).
  Append each frame's bytes to the engine's ring buffer / queue.
- **Engine contract (this is what the prototype proves):** a stream of
  PCM16 16 kHz mono frames, in order, no gaps, no resampling. The
  engine must not care whether frames came from a local mic or the
  phone — same queue, same format.
- **Mic switching:** the PC app treats "Phone" as a mic source in its
  existing source selector, alongside the local mic. Switching sources
  swaps the producer feeding the queue; the engine is untouched.
- **Failure handling:** if the peer connection drops (phone loses
  signal), the app shows "Phone disconnected — tap to reconnect" and
  falls back to the local mic if one is available; it never types
  silence or garbage. Reconnect = re-pair (one QR scan) or, if the
  session is still live, automatic ICE restart.
- **Prototype files in this folder** (`relay_server.py`,
  `test_client.py`) are the executable form of the engine contract:
  they prove framed PCM16 arrives intact. They are not shipped in the
  Windows app; the shipped path is `aiortc` (§4). Keep them as the
  regression test for the ingest contract.

## 9. Android companion app — build-ready spec

**Not built here** — no Android SDK exists on this VM. This section is
written so a developer (or a later build track with an SDK) can build
it without re-deciding anything.

- **Stack:** Kotlin, minSdk 26 (Android 8.0), targetSdk 34. Single
  activity + foreground service. No paid libraries.
- **Audio capture:** `AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION,
  16000, CHANNEL_IN_MONO, ENCODING_PCM_16BIT, bufferSize)`.
  Read in a loop, 320-sample (20 ms) reads. Handle `RECORD_AUDIO`
  permission + the Android 12+ `FOREGROUND_SERVICE_MICROPHONE`
  foreground-service type.
- **Opus encoder:** two acceptable options — (a) **Concentus**
  (pure-Java Opus, no NDK, easiest build), or (b) **libopus via JNI**
  (best efficiency, needs NDK). v1: Concentus, 16 kHz mono, 24 kbps,
  20 ms frames. If CPU use on low-end phones proves high, switch to
  (b) — the packet format is identical, so the PC side does not change.
- **WebRTC:** Google `org.webrtc` (libwebrtc) via Maven
  (`org.webrtc:google-webrtc`). One `PeerConnection` with an audio
  track fed by a custom `AudioSource` pushing the encoded frames, or
  simpler: use libwebrtc's built-in Opus encoder by feeding it raw
  PCM through `JavaAudioDeviceModule` with a custom capturer. Either
  way the wire format is standard WebRTC Opus — the PC side is
  unchanged.
- **Signaling client:** OkHttp WebSocket to the `wss://` URL from the
  QR code; sends `join` + forwards SDP/ICE to the `PeerConnection`.
- **QR scan:** ML Kit Barcode Scanning (free, on-device) or ZXing
  (`com.journeyapps:zxing-android-embedded`). Camera permission is
  used only for the scan, then released.
- **UI (one screen):** big mic button (tap to talk / tap to mute),
  connection state ("Scanning… / Connecting… / Connected — speak now /
  Disconnected"), live input level meter, session timer, "End" button.
  Keep it to one screen — this app does one job.
- **Background behaviour:** foreground service with a persistent
  notification ("Phone mic active — tap to stop") so Android does not
  kill the stream. Prompt for battery-optimisation exemption on first
  run; do not silently fight the OS.
- **Permissions:** `RECORD_AUDIO`, `INTERNET`, `FOREGROUND_SERVICE`,
  `FOREGROUND_SERVICE_MICROPHONE`, `CAMERA` (QR scan only),
  `POST_NOTIFICATIONS` (Android 13+). No location, no contacts, no
  storage.
- **Reconnect:** on network drop, ICE restart automatically for up to
  60 s; after that, show "Connection lost — scan again" and return to
  the QR screen.
- **What the app must never do:** record when not connected, store
  audio on the phone, send audio anywhere except the paired PC session,
  or run without the visible foreground notification.

## 10. Files in this folder

| File | What it is |
|---|---|
| `PHONE-MIC.md` | This document — architecture, pairing, security, data use, Android spec. |
| `relay_server.py` | PC-side relay prototype: WebSocket server, pairing-code handshake, writes received PCM16 16 kHz stream to a wav. |
| `test_client.py` | Test client: streams a wav to the server in 20 ms chunks, fast or real-time paced, verifies the server's frame count. |
| `received.wav` | Verification artifact — the stream received in the test (§11). |
| `server.log` | Verification artifact — server-side log of the test runs. |
| `.venv/` | Python venv (Python 3.12.3) with `websockets` 17.4, created to run the prototype. Re-run with `.venv/bin/python`. |

Run the prototype:
```bash
# terminal 1 — server (pairing code 123456, localhost only)
.venv/bin/python relay_server.py --host 127.0.0.1 --port 8765 \
    --out received.wav --code 123456

# terminal 2 — client (streams the 16 kHz test wav, real-time paced)
.venv/bin/python test_client.py --code 123456 --realtime
# omit --realtime to send as fast as the socket takes it
```

## 11. Verification evidence (run on this VM, 2026-11-27)

Test audio: `~/workspace/goals/goal/hidden_files/test-audio-16k.wav` —
mono PCM16 16 kHz, 465,176 samples, 29.073 s.

**Test 1 — fast stream (chunks as fast as the socket takes them):**
```
$ .venv/bin/python test_client.py --code 123456
source: ../../hidden_files/test-audio-16k.wav — 465176 samples, 29.073 s
paired, session 89228b21
sent 465176 samples in 0.30 s (930352 bytes, 1453 chunks)
server: {'type': 'done', 'frames': 465176, 'bytes': 930352,
         'duration_s': 29.073, 'file': 'received.wav'}
STREAM OK — server received all 465176 samples (29.073 s), no loss
```

**Test 2 — byte-for-byte integrity (SHA-256 of the PCM payloads):**
```
source frames: 465176  received frames: 465176
source sha256:   a03a3815f293891305f31f6d0093f3cb2c5b356742a57f23adc48bd0cf028f29
received sha256: a03a3815f293891305f31f6d0093f3cb2c5b356742a57f23adc48bd0cf028f29
PCM IDENTICAL: True
```
Not just the same length — the same bytes. The streamed audio arrives
intact.

**Test 3 — wrong pairing code is rejected:**
```
$ .venv/bin/python test_client.py --code 999999
websockets.exceptions.ConnectionClosedError: received 4001 (private use)
bad pairing code
```
Server log: `[0d5a4a35] REJECTED: wrong pairing code from ('127.0.0.1', 58002)`.
No audio is accepted without the right code.

**Test 4 — real-time paced stream (20 ms chunks, live-mic timing):**
```
$ .venv/bin/python test_client.py --code 123456 --realtime
sent 465176 samples in 29.08 s (930352 bytes, 1453 chunks)
server: {'type': 'done', 'frames': 465176, 'bytes': 930352,
         'duration_s': 29.073, 'file': 'received.wav'}
STREAM OK — server received all 465176 samples (29.073 s), no loss
```
29.08 s wall-clock for 29.073 s of audio: pacing holds, no drift, no
loss at live speed.

Server log (`server.log`) records all four sessions, including the
rejection. `received.wav` in this folder is the received stream from
Test 4.

## 12. What is placeholder / spec-only, and what could NOT be verified

**Built and verified here:**
- PC-side audio ingest contract (PCM16 16 kHz over a socket → intact
  wav), fast and real-time paced, plus pairing-code rejection.
- Architecture, signaling choice, TURN plan, QR flow, security model,
  data-use maths.

**Spec-only (written, not built):**
- The WebRTC production transport (`aiortc` on PC, `org.webrtc` on
  Android) — the prototype deliberately uses a WebSocket to isolate
  and prove the ingest contract; the WebRTC layer is specified in §4
  and §9 but no WebRTC code was written or run here.
- The Android companion app (§9) — no Android SDK on this VM.
- The Opus encode/decode step — specified end-to-end (§4), but the
  prototype passes PCM16 directly, so no Opus codec ran in the test.
- The signaling server on the VPS and the coturn install — specified
  (§2, §3), not provisioned.

**Could not be verified (needs his phone / his accounts):**
- A real phone on mobile data pairing via QR and streaming through
  Cloudflare TURN — the core "works over the internet" claim. The
  architecture is designed for it (both sides outbound to TURN), but
  only a real phone on mobile data proves it.
- Cloudflare TURN free-tier provisioning — needs his Cloudflare
  account; no sign-in was done here and none should be done by an
  agent without his say-so.
- coturn on his VPS — not installed here; needs a VPS session.
- Real-world latency and jitter-buffer behaviour on a mobile network.

**Suggested next step (one line):** when the Android app exists, the
first live test is phone on mobile data → QR pair → 60 s of speech →
check the PC engine's transcript against what was said; that single
test closes every item in the "could not be verified" list above.

## 13. Track B — PC-side production relay path (built 2026-11-28)

**Status:** built and verified on this VM as far as this VM allows;
the live internet leg still needs his phone/PC/VPS. Full numbers in
`VERIFICATION-2026-11-28.md`.

- `signaling_server.py` — production signaling (register/join,
  single-use 6-digit codes, 10-min TTL, 5-strike lockout): **18/18
  checks pass** (`test_signaling.py`, twice incl. a TTL=2 expiry run).
- `webrtc_pc.py` — aiortc PC peer, Opus → PCM16 16 kHz → engine queue
  (same format as the local mic). Codec path verified: full 29.073 s
  clip, correlation **0.9935** at the fixed 6.5 ms Opus lag, 1453
  frames, all exactly 640 bytes. aiortc 1.17.0 runs on av 16.1.0 (the
  engine pin) with identical results — the Windows single-venv
  packaging option is now the leading plan.
- `turn_credentials.py` — TURN REST mint/verify (HMAC-SHA1), CLI works.
- `relay_server.py` hardened (IP lockout, session TTL, single-use
  codes file, per-session outputs) with the wire protocol unchanged:
  real-time 29.07 s stream still **SHA-256 byte-identical**
  (465,176/465,176 samples), wrong code still rejected (4001),
  drop-and-reconnect **7/7 pass** (fresh code, full stream completes).
- **NOT verifiable on this VM (sandbox blocks it):** any live aiortc
  peer connection (UDP blocked, aioice EPERM) and any non-loopback
  relay path (198.19.0.2 intercepted, Tailscale IP unbindable, IPv6
  ULA connect EPERM). First live test stays DEPLOY.md §7: phone on
  mobile data → QR pair → 60 s speech → transcript check.
- `main.py` was deliberately NOT edited: no audio-capture seam exists
  yet (Milestone 1); the call site is documented in
  `phone_mic_source.py`. Nothing outside `phone/` was touched.

## 14. Network-universality fix — `iceServers` in `joined` (2026-11-28)

**The bug (confirmed in code, both sides):** the Android app's
`SignalingClient` parses `json.optJSONArray("iceServers")` from the
server's `joined` reply and passes the list to
`PeerConnectionManager.createConnection` (android `README-BUILD.md`
§6 documents the same contract) — but `signaling_server.py` `_join`
sent only `{"type":"joined","session_id":…}`. No `iceServers` at all.
On mobile data behind carrier-grade NAT the phone therefore built a
host/srflx-only `PeerConnection` with zero TURN servers and the call
failed — while the TURN config, the minting code, and the Android
parser all existed and were correct. The fallback chain was broken
at the signaling layer, the one place nobody had looked.

**The fix (this folder only — `phone/android/` untouched, an APK
build is in progress there):**
- `signaling_server.py`: `register` may now carry `ice_servers`
  (the PC's fresh Cloudflare TURN creds — sanitised, capped at 8,
  never logged, forwarded verbatim); `_join` replies with
  `iceServers` = PC entries first + two server-minted coturn entries
  (`turn:` UDP, `turns:` TCP, one shared 1-hour credential from
  `turn_credentials.mint` / `TURN_SECRET`). No `TURN_SECRET` → a
  clear warning is logged and the phone gets only what the PC sent;
  nothing at all → an empty list plus an explicit "EMPTY iceServers"
  warning. Single-use code / lockout / TTL behaviour unchanged.
- `webrtc_pc.py`: `connect()` now sends its `ice_servers` in
  `register` (new `ice_servers_to_json` helper). `build_ice_servers`
  verified against aiortc: `urls` as a string or a list both pass
  through unchanged (checked live, not assumed); it now also accepts
  a legacy singular `url` key and skips malformed entries with a
  warning instead of crashing.
- `phone_mic_source.py`: documents that `connect()` carries the
  config's `ice_servers` in `register`.
- `config.example.json` / `DEPLOY.md` / this file: the chain is now
  documented truthfully — including the cases where it fails (§3
  table). `DEPLOY.md` §8 gains triage rows for empty-`iceServers`
  joins and UDP-blocked networks.

**Tests (all run 2026-11-28 on this VM):** `test_signaling.py`
**30/30** twice (TTL 600 and TTL 2 — the TTL-2 run covers expiry),
including the three new checks: `joined` carries the coturn `turn:`
entry when `TURN_SECRET` is set; `joined` carries the PC-provided
Cloudflare entry first, verbatim; no secret + no PC entry → empty
list and a logged warning. New `test_ice_servers.py` **16/16**
(string/list `urls`, legacy `url`, malformed entries skipped,
round-trip, plus a wire check proving `PhoneMicReceiver.connect()`
sends its `ice_servers` in `register` to a stub signaling server
and then sends its SDP offer). `test_webrtc_loopback.py` codec path **5/5**.
Relay regression on loopback still **STREAM OK, 465,176/465,176
samples**. `test_reconnect.py` could NOT run here — it needs a
non-loopback interface and `198.19.0.2` is intercepted on this VM
(pre-existing sandbox limit, documented 2026-11-28 §13;
`relay_server.py` untouched by this change).

**Still honestly pending — the real-phone live test:** a phone on
mobile data → QR pair → 60 s of speech → transcript check (DEPLOY.md
§7). That single test is what proves the TURN chain end-to-end
through a real carrier NAT, including the TCP fallback on a
UDP-blocking network. Nothing in this fix claims it.
