# Deploy notes — phone-mic signaling + TURN on the VPS (Track B)

**Do NOT run these commands blindly.** Nothing here provisions anything
— this is the checklist for a human (or a later VPS session) with his
accounts. The signaling server and coturn were NOT installed by this
track; they were built and verified on this VM only.

## 0. What runs where (final shape)

| Piece | Where | Cost |
|---|---|---|
| `signaling_server.py` | VPS, behind Caddy/nginx, `wss://signal.shopmartify.com` | $0 (existing VPS) |
| coturn (fallback TURN) | Same VPS, UDP 3478 / TLS 5349 | $0 |
| Cloudflare TURN (primary) | Cloudflare Calls, dashboard token | $0 (free tier 1,000 GB/mo) |
| PC app (`webrtc_pc.py`) | Mim's Windows PC | $0 |
| Android app (Track A) | His phone | $0 |

## 1. VPS — signaling server

```bash
# On the VPS (as ubuntu — the deploy user, NOT root):
sudo apt install python3-venv -y
mkdir -p /opt/phone-mic && cd /opt/phone-mic
python3 -m venv .venv
.venv/bin/pip install websockets
# Copy from this repo folder: signaling_server.py, turn_credentials.py
```

systemd unit — `/etc/systemd/system/phone-signaling.service` (root):

```ini
[Unit]
Description=VoiceKeyboard phone-mic signaling
After=network-online.target
Wants=network-online.target

[Service]
User=ubuntu
WorkingDirectory=/opt/phone-mic
# Secret for minting TURN credentials (same value as coturn's
# static-auth-secret). Generate: openssl rand -hex 32
EnvironmentFile=/etc/phone-mic.env
ExecStart=/opt/phone-mic/.venv/bin/python signaling_server.py \
    --host 127.0.0.1 --port 8766 --session-ttl 600
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

`/etc/phone-mic.env` (root-owned, `0600`):

```
TURN_SECRET=<openssl rand -hex 32 — SAME value as /etc/turnserver.conf>
# Optional overrides (defaults shown — change only if coturn runs
# under a different host/port):
# TURN_URL=turn:turn.shopmartify.com:3478
# TURNS_URL=turns:turn.shopmartify.com:5349?transport=tcp
```

Without `TURN_SECRET` the server still runs, but it can mint no
coturn fallback: `joined` then carries only what the PC provided,
and the server logs a warning on every such join. **Do not deploy
without it** — a phone on mobile data with no TURN gets nothing.

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now phone-signaling
sudo systemctl status phone-signaling
# Health check (plain ws, localhost only):
#   python3 -c "import asyncio,websockets,json; ..."
#   or: send {"type":"ping"} -> expect {"type":"pong"}
```

## 2. VPS — reverse proxy + TLS (Caddy, simplest)

```caddy
signal.shopmartify.com {
    reverse_proxy 127.0.0.1:8766
}
```

Caddy gets the Let's Encrypt cert automatically. nginx equivalent:
proxy `wss://signal.shopmartify.com` to `127.0.0.1:8766` with
`proxy_http_version 1.1`, `Upgrade` / `Connection "upgrade"` headers,
and `proxy_read_timeout 3600s` (pairing sessions live up to 10 min,
calls longer). **The signaling server itself must never be exposed
directly** — it binds 127.0.0.1 and refuses non-localhost binds without
`--allow-remote`.

## 3. VPS — coturn (fallback TURN)

```bash
sudo apt install coturn -y
sudo cp coturn.conf.example /etc/turnserver.conf
# Edit /etc/turnserver.conf: static-auth-secret (openssl rand -hex 32),
# external-ip=<VPS public IP>, uncomment cert/pkey for TLS.
sudo ufw allow 3478/udp
sudo ufw allow 5349/tcp
sudo ufw allow 49152:65535/udp
sudo systemctl enable --now coturn
```

Test from any machine (needs a TURN client; `turnutils_uclient`
ships with coturn):

```bash
turnutils_uclient -u <expiry-epoch> -w <hmac-password> \
    -p 3478 turn.shopmartify.com
```

Mint the test credential first with `turn_credentials.py`:

```bash
TURN_SECRET='<same secret>' python3 turn_credentials.py --ttl 3600
```

## 4. Cloudflare TURN (primary) — needs his Cloudflare account

1. Cloudflare dashboard → Calls → TURN → create credentials.
2. Cloudflare issues time-limited `username`/`credential` pairs from
   its API — the PC app fetches a fresh pair per session (never
   hardcode one; they expire).
3. **How the phone actually gets them (PHONE-MIC.md §14 — read this,
   the chain was broken before 2026-11-28):** the PC app sends its
   fresh Cloudflare entry in its signaling `register` message as
   `ice_servers`; the signaling server forwards those entries verbatim
   to the phone in its `joined` reply and appends its own coturn
   fallback entries (minted per join from `TURN_SECRET`). The phone
   builds its `PeerConnection` from that one combined list —
   Cloudflare first, coturn second. The client tries them in order —
   fallback is automatic, no user action. **Nothing in `config.json`
   reaches the phone directly** — `config.json` only tells the PC app
   what to fetch/send.
4. Free tier: 1,000 GB/month relayed. At ~11 MB/hour dictation that is
   ~90,000 hours/month — effectively unlimited for one user.

**Nobody has signed into Cloudflare in this track.** Do not let an
agent sign in without his say-so.

## 5. PC app — config

Copy `config.example.json` to `config.json` next to `webrtc_pc.py`
and fill in:

* `signaling_url`: `wss://signal.shopmartify.com`
* `ice_servers[0]`: Cloudflare TURN URL + fresh credentials
  (fetched per session by the PC app — see §4 step 3 for how they
  reach the phone; the PC app sends them in `register`, it does not
  hand the phone a config file)
* `ice_servers[1..2]`: the coturn shape (`turn:` + `turns:` TCP) is
  documented in `config.example.json`, but the signaling server
  appends those entries itself per join — the PC app does not need
  to mint coturn credentials for the phone.

The phone never sees the shared secret, and neither app stores a
long-lived TURN password. Cloudflare credentials live ~1 hour from
fetch; coturn credentials live 1 hour from the join that minted them.

## 6. QR pairing (what the user sees)

1. PC app → "Use phone as microphone" → session + 6-digit code →
   QR: `{"v":1,"s":"wss://signal.shopmartify.com","i":"<session_id>","c":"123456"}`
2. Phone app → "Scan to pair" → camera reads QR → joins.
3. Both show "Connected — speak now". Either side ends it; the code
   can never be reused.

## 7. First live test (the one that closes the loop)

Phone on **mobile data** (not Wi-Fi) → QR pair → 60 s of speech →
check the PC engine's transcript against what was said. That single
test proves: signaling over the internet, TURN relay through
carrier-grade NAT, Opus decode, and the engine handoff — everything
this track could NOT verify on this VM (no real phone, no accounts).

## 8. Failure symptoms (quick triage)

| Symptom | Likely cause | Check |
|---|---|---|
| QR scan joins, then nothing | Signaling reachable but TURN blocked | `turnutils_uclient` test (§3); VPS firewall relay range |
| "Paired but silent" | TURN allocated, media not flowing | coturn logs; UDP 3478 open; relay ports 49152–65535 |
| Join rejected at once | Wrong/expired code, or session locked | Fresh QR (codes are single-use, 10-min) |
| PC never sees the phone join | Signaling down / proxy misconfigured | `systemctl status phone-signaling`; Caddy log |
| Works on Wi-Fi, not mobile data | Carrier NAT needs TURN; TURN unreachable | Cloudflare TURN credentials fresh? coturn up? |
| Joined, then the call never connects on mobile data | Phone got no TURN in `joined` (empty `iceServers`) | Signaling log: look for "EMPTY iceServers" / "no TURN_SECRET" warnings — set `TURN_SECRET` in `/etc/phone-mic.env` (§1) and check the PC app actually sends its Cloudflare entry in `register` |
| Works on most networks, fails on one that blocks UDP | UDP blocked; needs the TCP fallback | `turns:turn.shopmartify.com:5349?transport=tcp` reachable? coturn TLS cert valid? TCP 5349 open in the firewall? |
