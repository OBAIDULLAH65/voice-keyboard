# Verification — phone-as-mic PC relay path (Track B), 2026-11-28

Test audio throughout: `~/workspace/goals/goal/hidden_files/test-audio-16k.wav`
— mono PCM16 16 kHz, 465,176 samples, 29.073 s, PCM SHA-256
`a03a3815f293891305f31f6d0093f3cb2c5b356742a57f23adc48bd0cf028f29`
(same file and hash as PHONE-MIC.md §11).

## 1. aiortc availability — PATH TAKEN: WebRTC (not the fallback)

| Venv | aiortc | av | Result |
|---|---|---|---|
| `phone/.venv` (prototype) | absent | absent | — |
| `~/whisper-venv` | absent | 16.1.0 | — |
| `app/venv`, `app/.venv` | absent | absent | — |
| **`phone/.venv-webrtc` (new)** | **1.17.0** | **19.0.2** | installed from wheels, no dev headers needed |
| **`phone/.venv-webrtc-av16` (new)** | **1.17.0** | **16.1.0** | aiortc runs on the engine's av pin — see §4 |

aiortc was installable, so the WebRTC path was built (deliverables
§2–§4). The WebSocket-relay hardening was ALSO done, because the relay
is the ingest regression test and deserves production hygiene — but it
is not the shipped transport. `av` 19.0.2 lives ONLY in
`.venv-webrtc`; it never entered any engine venv (faster-whisper 1.2.1
needs av 16.1.0 — ARCHITECTURE.md §3).

## 2. Signaling server — 18/18 checks, twice

`test_signaling.py` (real server in-process + real WebSocket clients):

| Run | Result |
|---|---|
| `--port 18766` (TTL 600) | **18/18 PASS** |
| `--port 18767 --ttl 2` (expiry scenario live) | **18/18 PASS** |

Covered: register accepted; join accepted; `peer_joined` reaches the
PC; SDP forwarded both ways; ICE forwarded; stray `{"type":"audio"}`
dropped, connection stays up (ping still answered); wrong code → 4401
(×4), 5th strike → 4403 lockout, right code after lock → 4403;
second join after pairing → 4405 (single-use); unknown session →
4404; phone disconnect → PC gets `peer_left`, session deleted
(re-join → 4404); join after TTL expiry → 4404.

## 3. TURN credentials — mint/verify round-trip

`turn_credentials.mint("test-secret-xyz", now=1700000000)` →
`username "1700003600"`, HMAC-SHA1 password
`gbwZrvqcsL0mpDouZSszSK2jaQs=`. `verify` returns True before expiry,
False after expiry, False with the wrong secret. CLI mint + `--verify`
both work.

## 4. WebRTC audio path — codec path 5/5 (×2 clips, ×2 av versions)

`test_webrtc_loopback.py` (default mode): 16 kHz wav → 48 kHz → Opus
encode (libopus, 24 kbps, 20 ms) → Opus decode → the REAL production
methods `PhoneMicReceiver._resample_frame()` + `_queue_pcm()`.

| Clip | av | Source → received | Δ | Corr (lag) | Mean abs diff | Frames |
|---|---|---|---|---|---|---|
| 5 s excerpt | 19.0.2 | 80,000 → 79,680 | −320 (1 frame) | **0.9916** (104 samples = 6.5 ms) | 243.67 LSB = 0.053 of RMS | 249, all 640 B |
| full 29.073 s | 19.0.2 | 465,168 → 464,960 | −208 (<1 frame) | **0.9935** (104 samples = 6.5 ms) | 188.88 LSB = 0.056 of RMS | 1453, all 640 B |
| 5 s excerpt | **16.1.0** | 80,000 → 79,680 | −320 | **0.9916** (104 samples) | 243.67 LSB = 0.053 of RMS | 249, all 640 B |

All 5 checks pass on every run. The 104-sample (6.5 ms) lag is the
fixed Opus algorithmic delay, not drift — correlation is computed at
the exact lag (two-stage search; a step-10-only search lands on lag
100 and reads 0.70 — that was a measurement artifact, found and fixed
during this verification, not an audio defect). The ~5% RMS error is
Opus 24 kbps quantisation noise; a broken path measured 1500 LSB /
33% of RMS. **av 16.1.0 gives bit-identical results to av 19.0.2** —
the Windows single-venv option (WEBRTC-MIGRATION.md) is now the
leading packaging plan, pending a `--live` run on a real PC.

## 5. Non-localhost relay test — BLOCKED BY THE SANDBOX (honest failure)

The task required the relay test over a non-localhost path. Three
real interfaces were tried; all three are blocked by this VM's
sandbox, each in a different way:

| Interface | Attempt | Exact result |
|---|---|---|
| `198.19.0.2` (host0 IPv4) | relay bound + listening; client to `ws://198.19.0.2:18765` | TCP connects, but the handshake gets `InvalidMessage: did not receive a valid HTTP response`; a raw socket send gets `Connection reset by peer`; the server log shows **no connection ever arrived** — the gateway NAT intercepts the traffic |
| `100.87.69.119` (Tailscale) | bind the relay | `OSError: could not bind on any address` — the address is not bindable in this namespace |
| `fd8b:4f84:7d32:99::2` (host0 IPv6 ULA) | relay bound + listening on `[fd8b:...::2]:18765`; client connects | `PermissionError: [Errno 1] Operation not permitted` on connect |

Same sandbox also blocks UDP outright (aioice `error_received([Errno 1]
Operation not permitted)` — see §6). **No non-loopback socket path
works on this VM, in either direction.** The relay streaming tests
below therefore ran on loopback, and the non-localhost leg is
explicitly UNVERIFIED — it needs a real machine (Mim's PC / the VPS),
where `test_reconnect.py --host <LAN-IP>` runs unchanged (it refuses
localhost unless `--allow-localhost` is passed).

## 6. Relay streaming tests (loopback — the part that COULD run here)

### 6a. Drop-and-reconnect — 7/7 PASS (`test_reconnect.py`)

Simulated phone, single-use codes file, per-session outputs:

| Check | Result |
|---|---|
| Partial stream sent before drop | 80,000 samples (5 s) |
| Code `111111` consumed (single-use) | gone from codes file |
| Reconnect with fresh code `222222`, full stream | server `done`: 465,176 frames, 930,352 bytes, 29.073 s |
| Two per-session wavs exist | `received-520f116b.wav`, `received-7d8852ff.wav` |
| Partial wav holds exactly 5 s | 80,000 samples |
| Full wav SHA-256 byte-identical to source | `a03a3815…` (465,176 samples) |
| Lockout: 6 wrong codes (separate server) | `[4001, 4001, 4001, 4001, 4403, 4403]` |

### 6b. Real-time paced regression (original PHONE-MIC.md §11 test, hardened relay)

* Fast + real-time: `sent 465176 samples in 29.07 s (930352 bytes,
  1453 chunks)` — 29.07 s wall for 29.073 s audio, no drift, no loss.
* Server: `done: 465176 samples, 930352 bytes, 29.073 s`.
* **PCM byte-identical: SHA-256 match (`a03a3815…`), 465,176 / 465,176
  samples.**
* Wrong code `999999` → `ConnectionClosedError: received 4001 bad
  pairing code`; server log `REJECTED: wrong pairing code`.

### 6c. Live WebRTC peer connection — NOT VERIFIABLE HERE

`test_webrtc_loopback.py --live` (two aiortc peers in-process):
exit code 1, 0 frames received, peer never reaches `connected`.
Root cause (proven, not assumed): the sandbox blocks UDP —
`aioice.ice: Connection(0) error_received([Errno 1] Operation not
permitted)`, ICE never leaves "gathering". The `--live` code is kept
for a real machine; on this VM its failure is an environment fact.
What the codec-path test (§4) DOES prove is everything downstream of
ICE/DTLS: Opus decode → 48 kHz → 16 kHz resample → exact 20 ms frames
on the engine queue.

## 7. What was NOT verified (needs his phone / PC / accounts)

* A real phone on mobile data pairing via QR and streaming through
  Cloudflare TURN — the core "works over the internet" claim.
* A live aiortc peer connection anywhere (UDP blocked here).
* The non-localhost relay leg (§5) — sandbox-blocked, needs a real machine.
* Cloudflare TURN provisioning (needs his Cloudflare account).
* coturn + signaling on his VPS (specified in DEPLOY.md, not provisioned).
* The app wiring in `main.py` — deliberately not done: no audio-capture
  seam exists yet (Milestone 1); the call site is documented in
  `phone_mic_source.py`.

## Files (this folder)

| File | What it is |
|---|---|
| `signaling_server.py` | Production signaling (register/join, 5-strike lockout, single-use codes, 10-min TTL) |
| `webrtc_pc.py` | aiortc PC peer: Opus → PCM16 16 kHz → engine queue |
| `phone_mic_source.py` | Phone-mic → engine adapter + documented `main.py` call site |
| `turn_credentials.py` | TURN REST mint/verify (HMAC-SHA1) + CLI |
| `coturn.conf.example` | coturn config for the VPS (secret = placeholder) |
| `config.example.json` | signaling URL + iceServers (Cloudflare first, coturn second) |
| `DEPLOY.md` | VPS deploy notes (systemd, Caddy, coturn, Cloudflare, first live test) |
| `WEBRTC-MIGRATION.md` | WebSocket → WebRTC cutover checklist + Windows av note |
| `test_signaling.py` | 18 signaling checks |
| `test_webrtc_loopback.py` | Codec-path test + `--live` loopback |
| `test_reconnect.py` | Drop-and-reconnect + lockout test |
| `relay_server.py` | Hardened (lockout, TTL, single-use codes file, per-session out) — wire protocol unchanged |
| `.venv-webrtc/` | aiortc 1.17.0 + av 19.0.2 + websockets (separate venv) |
| `.venv-webrtc-av16/` | aiortc 1.17.0 + av 16.1.0 (proves the engine-pin option) |
| `verify-2026-11-28/` | Artifacts: `received-realtime.wav` (SHA-identical), reconnect wavs + logs, server logs |
