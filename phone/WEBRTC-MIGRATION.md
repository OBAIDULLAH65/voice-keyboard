# WebRTC migration — from the WebSocket prototype to the production path

**Status 2026-11-28:** the WebRTC PC side is BUILT and verified in
loopback on this VM (see VERIFICATION-2026-11-28.md). This file is the
cutover checklist: what changes, what stays, and what still needs a
real phone / accounts.

## What already changed (this track)

| Before (prototype) | After (production) | File |
|---|---|---|
| Single fixed pairing code (`--code`) | Per-session 6-digit code, single-use, 10-min expiry, 5-strike lockout | `signaling_server.py` |
| One socket, PCM over WebSocket | SDP/ICE only over signaling; audio over WebRTC Opus + DTLS-SRTP via TURN | `webrtc_pc.py` |
| Server writes a wav | PC decodes Opus → PCM16 16 kHz → engine queue (same format as local mic) | `webrtc_pc.py` `PhoneAudioSource` |
| Long-lived anything | TURN credentials minted per session, 1-hour TTL, HMAC-SHA1 | `turn_credentials.py` |
| No deploy story | systemd + Caddy + coturn notes | `DEPLOY.md`, `coturn.conf.example` |

## What stays (do NOT delete)

* `relay_server.py` + `test_client.py` — the **regression test for the
  audio ingest contract** (PHONE-MIC.md §8). The WebRTC path is
  verified by frame count + similarity, never by SHA-256 (resampling
  48 kHz → 16 kHz is not bit-identical by nature). The relay is the
  only place a byte-identical SHA-256 check is meaningful, and it is
  the fastest way to catch an engine-input regression. This track also
  hardened it (5-strike IP lockout, 10-min session TTL, single-use
  codes file, per-session outputs) without changing its wire protocol.
* `PHONE-MIC.md` — the architecture doc; §§1–8 still govern.

## Cutover steps (in order — each is independently verifiable)

1. **PC app wiring (app track, Milestone 1).** When live mic capture
   lands, wire `phone_mic_source.start_phone_mic()` into
   `start_dictation()` behind `config.phone_mic_enabled` (the setting
   already exists in `ui/config.py`). The call site is written out in
   `phone_mic_source.py`'s docstring. Do NOT wire it before Milestone 1
   — there is no audio-capture seam in `main.py` yet, and dead code
   wired to a tray button that does nothing is worse than no code.
2. **VPS: signaling + coturn.** Follow `DEPLOY.md` §§1–3. Verify with
   `test_signaling.py` against the live `wss://` URL (it takes a
   `--url` flag) before any phone is involved.
3. **Cloudflare TURN.** `DEPLOY.md` §4 — needs his Cloudflare account.
   Verify a minted credential with
   `turn_credentials.py --verify USER:PASS` and a `turnutils_uclient`
   allocation before putting it in `config.json`.
4. **Android app (Track A).** Implements PHONE-MIC.md §9 against the
   signaling protocol in `signaling_server.py`'s docstring. The PC
   side does not change when Track A lands — the wire format is
   standard WebRTC Opus.
5. **First live test.** Phone on mobile data → QR pair → 60 s speech →
   transcript check (`DEPLOY.md` §7). This is the only test that proves
   the "works over the internet" claim; everything before it is a
   rehearsal.
6. **Retire the relay from the app path — but keep the files.** The
   Windows app ships `webrtc_pc.py`, never `relay_server.py`. The
   relay stays in this folder as the ingest regression test.

## If aiortc had NOT been installable (it was — see below)

The fallback plan was: harden `relay_server.py` into the production
WebSocket relay (session expiry, lockout, reconnect) and ship THAT as
the v1 phone-mic transport, with the phone streaming Opus… no — with
the phone streaming raw PCM over `wss://` to the VPS relay, which
forwards to the PC. That path was NOT taken because it has a real cost:
raw PCM is 256 kbps ≈ 115 MB/hour on mobile data (vs ~11 MB/hour for
Opus), and it needs the PC to expose a reachable port or the relay to
hold both sockets. It would have worked, but it would have been the
worse product. The hardening was done anyway (relay now has lockout,
TTL, single-use codes, per-session outputs) because the relay is the
regression test and deserves production hygiene.

**Why the WebRTC path was taken:** `aiortc` 1.17.0 + `av` 19.0.2
installed cleanly from wheels into a dedicated venv
(`phone/.venv-webrtc`) — no dev headers needed, no build from source.
The one constraint: av 19.0.2 MUST NOT enter the engine venvs
(faster-whisper 1.2.1 needs av 16.1.0 — proven 2026-11-28). The
separate venv is the whole mitigation; `webrtc_pc.py` refuses to run
without aiortc and says so plainly.

## Windows packaging note (for the packaging track)

**Update 2026-11-28 — the av conflict may not exist.** aiortc 1.17.0
declares av >= 14, < 20, and the codec path was verified RUNNING on
av 16.1.0 (the engine pin) with bit-identical results to av 19.0.2
(corr 0.9916, mean abs 243.67 LSB on the same 5 s clip — see
VERIFICATION-2026-11-28.md). So option (3) — one venv, av 16.1.0 for
both faster-whisper and aiortc — is now the LEADING option. What is
still unproven is aiortc's peer-connection/ICE layer on av 16 (it
needs working UDP, which this VM blocks), so the first Windows build
should still run the `--live` loopback test on the PC before
committing to a single venv. If that passes, the separate-helper-
process option (1) is unnecessary. Do NOT silently install aiortc
into the main app venv and hope — run the `--live` test first.
