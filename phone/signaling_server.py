#!/usr/bin/env python3
"""Production signaling server — voice-typing keyboard, phone-as-mic (Track B).

What this is
------------
The pairing-gated WebSocket signaling server from PHONE-MIC.md §2/§5/§6,
option A: a tiny ``asyncio`` + ``websockets`` server on the VPS, behind
Caddy/nginx with Let's Encrypt for ``wss://``. It carries ONLY tiny JSON
messages (SDP offer/answer, ICE candidates, pairing hello). It NEVER sees
audio — media goes phone <-> TURN <-> PC over DTLS-SRTP (see
``webrtc_pc.py``).

Protocol (JSON over wss://, one connection = one side of one session)
----------------------------------------------------------------------
PC   -> server: {"type": "register", "session_id": "<uuid>",
                 "pairing_code": "123456",
                 "ice_servers": [                     # OPTIONAL, but the
                   {"urls": "turn:turn.cloudflare.com:3478",  # phone only
                    "username": "<fresh Cloudflare user>",    # gets TURN
                    "credential": "<fresh Cloudflare cred>"}]}# via "joined"
  <- {"type": "registered", "session_id": "<uuid>", "expires_in_s": 600}
Phone -> server: {"type": "join", "session_id": "<uuid>",
                  "pairing_code": "123456"}
  <- {"type": "joined", "session_id": "<uuid>",
      "iceServers": [   # PC-provided entries FIRST (verbatim), then the
        {"urls": ..., "username": ..., "credential": ...},  # server-minted
        {"urls": "turn:turn.shopmartify.com:3478", ...},    # coturn fallback
        {"urls": "turns:turn.shopmartify.com:5349?transport=tcp", ...}]}
  PC also gets: {"type": "peer_joined", "session_id": "<uuid>"}
Then either side sends:
  {"type": "sdp", "sdp": {...}}        — forwarded verbatim to the peer
  {"type": "ice", "candidate": {...}}  — forwarded verbatim to the peer
Anything else is dropped (logged, connection kept). Either side
disconnecting notifies the peer {"type": "peer_left"} and deletes the
session.

Security (PHONE-MIC.md §6):
* Pairing code gates everything — no SDP/ICE is forwarded before a
  correct ``join``. Codes are 6 digits, single-use, 10-minute expiry.
* 5-strike lockout: 5 wrong codes for one session locks it; further
  joins get close 4403. Guessing a live code in its window is
  5 tries in 1,000,000.
* Sessions expire 10 minutes after ``register``; expired sessions are
  swept every 30 s and their sockets closed (4404).
* No audio, no storage, no inbound ports on the PC — both sides make
  outbound connections only.

Close codes (private-use range 4xxx):
  4401 bad pairing code        4402 malformed / wrong message
  4403 session locked (5 strikes)  4404 unknown / expired session
  4405 duplicate registration / session already paired

TLS: this server binds plain ``ws://`` on 127.0.0.1 by default and is
meant to sit behind a reverse proxy that terminates TLS (see
DEPLOY.md). ``--tls-cert/--tls-key`` enables direct ``wss://`` for
testing; do not expose that directly without a firewall.

Usage:
  python signaling_server.py [--host 127.0.0.1] [--port 8766]
                             [--session-ttl 600] [--log signaling.log]
  # behind Caddy/nginx: proxy wss://signal.example.com -> 127.0.0.1:8766

Dependencies: websockets (pip install websockets). Python >= 3.10.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import ssl
import sys
import time
import uuid

try:
    import websockets
    from websockets.asyncio.server import serve
except ImportError:  # pragma: no cover
    sys.exit("websockets is not installed. Run: pip install websockets")

try:
    # Same folder, stdlib-only. Used to mint the per-join coturn
    # fallback credential (PHONE-MIC.md §6, TURN REST scheme).
    from turn_credentials import mint as _mint_turn, to_ice_server as _to_ice
except ImportError:  # pragma: no cover - missing helper, no fallback
    _mint_turn = None
    _to_ice = None

__all__ = ["SignalingServer"]

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8766
DEFAULT_SESSION_TTL_S = 600       # 10 minutes, PHONE-MIC.md §2
MAX_FAILED_ATTEMPTS = 5           # 5-strike lockout, PHONE-MIC.md §6
SWEEP_INTERVAL_S = 30
# Coturn fallback URLs (DEPLOY.md §3, config.example.json). Overridable
# with TURN_URL / TURNS_URL env vars or --turn-url / --turns-url.
# The turns: entry is TCP — it is what saves calls on networks that
# block UDP outright (see PHONE-MIC.md §3, "restrictive networks").
DEFAULT_TURN_URL = "turn:turn.shopmartify.com:3478"
DEFAULT_TURNS_URL = "turns:turn.shopmartify.com:5349?transport=tcp"
MAX_ICE_SERVERS = 8               # cap on PC-provided entries per session

_CODE_RE = re.compile(r"^\d{6}$")
_SESSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-]{0,63}$")

CLOSE_BAD_CODE = 4401
CLOSE_BAD_MESSAGE = 4402
CLOSE_LOCKED = 4403
CLOSE_UNKNOWN_EXPIRED = 4404
CLOSE_DUPLICATE = 4405

# Only these message types are ever forwarded between peers. Anything
# else is dropped — the signaling channel must never become a generic
# pipe (and must never carry audio).
FORWARDABLE = {"sdp", "ice"}


class _Session:
    """One pairing session: a PC side and a phone side, at most."""

    def __init__(self, session_id: str, pairing_code: str, ttl_s: int):
        self.session_id = session_id
        self.pairing_code = pairing_code
        self.created_at = time.monotonic()
        self.expires_at = self.created_at + ttl_s
        self.failed_attempts = 0
        self.locked = False
        self.paired = False          # True once a phone has joined
        self.pc_ws = None            # websocket of the registering PC
        self.phone_ws = None         # websocket of the joining phone
        self.ice_servers: list[dict] = []  # PC-provided TURN entries from
        # register (Cloudflare creds, fetched fresh per session by the PC
        # app). Forwarded verbatim to the phone in "joined". Never logged.

    def expired(self) -> bool:
        return time.monotonic() >= self.expires_at

    def remaining_s(self) -> int:
        return max(0, int(self.expires_at - time.monotonic()))


class SignalingServer:
    """Pairing-gated signaling. Usable in-process (tests) or via main()."""

    def __init__(self, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
                 session_ttl_s: int = DEFAULT_SESSION_TTL_S,
                 log: logging.Logger | None = None,
                 turn_secret: str | None = None,
                 turn_url: str | None = None,
                 turns_url: str | None = None):
        self.host = host
        self.port = port
        self.session_ttl_s = session_ttl_s
        self.log = log or logging.getLogger("signaling")
        # TURN fallback minted per join (PHONE-MIC.md §3/§6). The secret
        # is the SAME value as coturn's static-auth-secret (DEPLOY.md §1);
        # it is read from the environment, never from a message, and never
        # logged. Pass turn_secret=None explicitly to disable the
        # fallback (tests do this); pass "" and it is also disabled.
        # NOTE: an explicit None here means "read the env"; callers that
        # want NO fallback must pass "".
        if turn_secret is None:
            turn_secret = os.environ.get("TURN_SECRET", "")
        self.turn_secret = turn_secret
        self.turn_url = turn_url or os.environ.get("TURN_URL",
                                                   DEFAULT_TURN_URL)
        self.turns_url = turns_url or os.environ.get("TURNS_URL",
                                                     DEFAULT_TURNS_URL)
        if not self.turn_secret:
            self.log.warning(
                "no TURN_SECRET — no coturn fallback TURN will be minted; "
                "joined iceServers will carry only what the PC provided "
                "(possibly nothing). Carrier-NAT phones will fail.")
        self.sessions: dict[str, _Session] = {}
        self._lock = asyncio.Lock()
        self._sweeper_task: asyncio.Task | None = None

    # -- ICE servers for "joined" ----------------------------------------

    @staticmethod
    def _sanitize_ice_servers(entries) -> list[dict]:
        """Keep only well-formed iceServers entries, verbatim in shape.

        Each entry keeps ``urls`` (string or list of strings, as sent —
        the Android contract allows both), plus ``username`` /
        ``credential`` / ``credentialType`` when present. Anything else
        (e.g. a stray ``note`` field) is stripped, malformed entries are
        dropped, and the list is capped — the signaling channel must
        never become a pipe for arbitrary JSON. Credentials are never
        logged by this function or its callers.
        """
        if not isinstance(entries, list):
            return []
        out: list[dict] = []
        for e in entries:
            if not isinstance(e, dict):
                continue
            urls = e.get("urls", e.get("url"))
            # Preserve the sender's shape verbatim: a string stays a
            # string, a list stays a list (the Android contract allows
            # both, and "forwarded verbatim" means verbatim).
            if isinstance(urls, str):
                if not urls:
                    continue
                kept_urls = urls
            elif isinstance(urls, list):
                kept = [u for u in urls if isinstance(u, str) and u]
                if not kept:
                    continue
                kept_urls = kept
            else:
                continue
            entry: dict = {"urls": kept_urls}
            for key in ("username", "credential", "credentialType"):
                if isinstance(e.get(key), str) and e[key]:
                    entry[key] = e[key]
            out.append(entry)
            if len(out) >= MAX_ICE_SERVERS:
                break
        return out

    def _coturn_ice_servers(self) -> list[dict]:
        """Mint one per-join coturn credential, two entries (UDP + TCP).

        Returns [] when no TURN_SECRET is configured (caller logs the
        warning) or when minting fails. The two entries share one
        credential (same expiry epoch): ``turn:`` UDP first, then
        ``turns:`` TCP for networks that block UDP.
        """
        if not self.turn_secret or _mint_turn is None:
            return []
        try:
            creds = _mint_turn(self.turn_secret)
        except Exception as exc:  # secret unusable — fail open, loudly
            self.log.warning("could not mint coturn credential: %s", exc)
            return []
        return [_to_ice(self.turn_url, creds),
                _to_ice(self.turns_url, creds)]

    def _joined_ice_servers(self, sess: _Session) -> list[dict]:
        """The full iceServers list the phone gets in ``joined``.

        PC-provided entries first (Cloudflare TURN, primary), then the
        server-minted coturn fallback (UDP + TCP). Order matters: WebRTC
        tries them in order.
        """
        servers = list(sess.ice_servers)
        coturn = self._coturn_ice_servers()
        if not coturn and not self.turn_secret:
            self.log.warning(
                "[%s] no TURN_SECRET configured — no coturn fallback TURN "
                "in joined; phone gets %d PC-provided server(s) only",
                sess.session_id, len(servers))
        servers.extend(coturn)
        if not servers:
            self.log.warning(
                "[%s] joined with EMPTY iceServers — no PC TURN and no "
                "coturn fallback. The phone builds a host/srflx-only "
                "PeerConnection: LAN may work, mobile data behind "
                "carrier-grade NAT will fail.", sess.session_id)
        return servers

    # -- lifecycle ------------------------------------------------------

    async def start(self):
        self._sweeper_task = asyncio.create_task(self._sweep_loop())
        self._server = await serve(self._handle, self.host, self.port,
                                   max_size=64 * 1024)  # SDP/ICE are small
        self.log.info("signaling listening on ws://%s:%d (session TTL %ds)",
                      self.host, self.port, self.session_ttl_s)

    async def stop(self):
        if self._sweeper_task is not None:
            self._sweeper_task.cancel()
        self._server.close()
        await self._server.wait_closed()

    async def _sweep_loop(self):
        while True:
            await asyncio.sleep(SWEEP_INTERVAL_S)
            async with self._lock:
                now_expired = [s for s in self.sessions.values()
                               if s.expired()]
                for sess in now_expired:
                    self.log.info("[%s] expired (TTL %ds)",
                                  sess.session_id, self.session_ttl_s)
                    del self.sessions[sess.session_id]
                    for ws in (sess.pc_ws, sess.phone_ws):
                        if ws is not None:
                            asyncio.create_task(
                                ws.close(CLOSE_UNKNOWN_EXPIRED, "session expired"))

    # -- connection handling ---------------------------------------------

    async def _handle(self, websocket):
        peer = websocket.remote_address
        self.log.info("connection from %s", peer)
        role = None            # "pc" | "phone"
        session = None
        try:
            async for raw in websocket:
                if not isinstance(raw, str):
                    await websocket.close(CLOSE_BAD_MESSAGE,
                                          "text JSON only")
                    return
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    await websocket.close(CLOSE_BAD_MESSAGE, "not valid JSON")
                    return
                if not isinstance(msg, dict) or "type" not in msg:
                    await websocket.close(CLOSE_BAD_MESSAGE,
                                          "message needs a type")
                    return
                mtype = msg["type"]

                if role is None:
                    # Unpaired socket: only register / join / ping allowed.
                    if mtype == "ping":
                        await websocket.send(json.dumps({"type": "pong"}))
                        continue
                    if mtype == "register":
                        session = await self._register(websocket, msg)
                        if session is None:
                            return  # _register already closed with reason
                        role = "pc"
                        continue
                    if mtype == "join":
                        session = await self._join(websocket, msg)
                        if session is None:
                            return  # _join already closed with reason
                        role = "phone"
                        continue
                    await websocket.close(CLOSE_BAD_MESSAGE,
                                          "first message must be register/join")
                    return

                # Paired socket: forward SDP/ICE only, nothing else.
                if mtype in FORWARDABLE:
                    await self._forward(session, role, msg)
                elif mtype == "ping":
                    await websocket.send(json.dumps({"type": "pong"}))
                else:
                    self.log.warning("[%s] dropped non-forwardable %r from %s",
                                     session.session_id, mtype, role)
                    # Connection stays up: a stray message is not an attack.
        except websockets.ConnectionClosed as e:
            self.log.info("connection closed (%s %s)", e.code, e.reason)
        finally:
            if session is not None:
                await self._detach(session, role)

    async def _register(self, websocket, msg) -> _Session | None:
        session_id = msg.get("session_id")
        code = str(msg.get("pairing_code", ""))
        if (not isinstance(session_id, str)
                or not _SESSION_RE.match(session_id)
                or not _CODE_RE.match(code)):
            await websocket.close(CLOSE_BAD_MESSAGE,
                                  "register needs session_id + 6-digit code")
            return None
        async with self._lock:
            existing = self.sessions.get(session_id)
            if existing is not None and not existing.expired():
                await websocket.close(CLOSE_DUPLICATE,
                                      "session_id already registered")
                return None
            if existing is not None:  # expired husk — drop it
                del self.sessions[session_id]
            sess = _Session(session_id, code, self.session_ttl_s)
            sess.pc_ws = websocket
            # Optional Cloudflare TURN creds, fetched fresh per session by
            # the PC app (webrtc_pc.connect sends them). Stored, never
            # logged, forwarded verbatim to the phone in "joined".
            sess.ice_servers = self._sanitize_ice_servers(
                msg.get("ice_servers"))
            self.sessions[session_id] = sess
        self.log.info("[%s] registered by PC, expires in %ds "
                      "(%d PC-provided ice server(s))",
                      session_id, self.session_ttl_s, len(sess.ice_servers))
        await websocket.send(json.dumps({
            "type": "registered", "session_id": session_id,
            "expires_in_s": sess.remaining_s()}))
        return sess

    async def _join(self, websocket, msg) -> _Session | None:
        session_id = msg.get("session_id")
        code = str(msg.get("pairing_code", ""))
        if (not isinstance(session_id, str)
                or not _SESSION_RE.match(session_id)
                or not _CODE_RE.match(code)):
            await websocket.close(CLOSE_BAD_MESSAGE,
                                  "join needs session_id + 6-digit code")
            return None
        async with self._lock:
            sess = self.sessions.get(session_id)
            if sess is None or sess.expired():
                if sess is not None:
                    del self.sessions[session_id]
                await websocket.close(CLOSE_UNKNOWN_EXPIRED,
                                      "unknown or expired session")
                return None
            if sess.locked:
                await websocket.close(CLOSE_LOCKED,
                                      "session locked after failed attempts")
                return None
            if sess.paired:
                await websocket.close(CLOSE_DUPLICATE,
                                      "session already paired (code single-use)")
                return None
            if code != sess.pairing_code:
                sess.failed_attempts += 1
                self.log.warning("[%s] wrong pairing code (%d/%d)",
                                 session_id, sess.failed_attempts,
                                 MAX_FAILED_ATTEMPTS)
                if sess.failed_attempts >= MAX_FAILED_ATTEMPTS:
                    sess.locked = True
                    self.log.warning("[%s] LOCKED after %d failed attempts",
                                     session_id, MAX_FAILED_ATTEMPTS)
                    await websocket.close(CLOSE_LOCKED, "session locked")
                else:
                    await websocket.close(CLOSE_BAD_CODE, "bad pairing code")
                return None
            # Correct code, first use: pair.
            sess.paired = True
            sess.phone_ws = websocket
            ice_servers = self._joined_ice_servers(sess)
        self.log.info("[%s] phone joined (code single-use, now spent; "
                      "%d ice server(s) in joined)",
                      session_id, len(ice_servers))
        await websocket.send(json.dumps({"type": "joined",
                                         "session_id": session_id,
                                         "iceServers": ice_servers}))
        if sess.pc_ws is not None:
            try:
                await sess.pc_ws.send(json.dumps(
                    {"type": "peer_joined", "session_id": session_id}))
            except websockets.ConnectionClosed:
                pass
        return sess

    async def _forward(self, session: _Session, role: str, msg: dict):
        target = session.phone_ws if role == "pc" else session.pc_ws
        if target is None:
            return  # peer not attached yet; SDP/ICE before pairing is dropped
        try:
            await target.send(json.dumps(msg))
        except websockets.ConnectionClosed:
            self.log.info("[%s] peer gone while forwarding %s",
                          session.session_id, msg["type"])

    async def _detach(self, session: _Session, role: str | None):
        """One side left: tell the peer and delete the session."""
        if role is None:
            return
        async with self._lock:
            current = self.sessions.get(session.session_id)
            if current is not session:
                return
            del self.sessions[session.session_id]
            peer_ws = session.phone_ws if role == "pc" else session.pc_ws
        if peer_ws is not None:
            try:
                await peer_ws.send(json.dumps(
                    {"type": "peer_left", "session_id": session.session_id}))
            except websockets.ConnectionClosed:
                pass
        self.log.info("[%s] %s left; session deleted", session.session_id, role)


async def _main_async(args) -> None:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if args.host not in ("127.0.0.1", "localhost") and not args.allow_remote:
        print("REFUSING to bind a non-localhost address without "
              "--allow-remote (signaling must sit behind the reverse proxy "
              "on the VPS; see DEPLOY.md)", file=sys.stderr)
        return 2
    ssl_ctx = None
    if args.tls_cert and args.tls_key:
        ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ssl_ctx.load_cert_chain(args.tls_cert, args.tls_key)
    server = SignalingServer(host=args.host, port=args.port,
                             session_ttl_s=args.session_ttl,
                             turn_url=args.turn_url,
                             turns_url=args.turns_url)
    await server.start()
    print(f"phone-mic signaling on ws://{args.host}:{args.port} "
          f"(TTL {args.session_ttl}s, TLS {'on' if ssl_ctx else 'off — proxy terminates TLS'})",
          flush=True)
    try:
        await asyncio.Future()
    except asyncio.CancelledError:
        pass
    finally:
        await server.stop()
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[2])
    ap.add_argument("--host", default=os.environ.get("SIGNAL_HOST", DEFAULT_HOST),
                    help="bind address (default 127.0.0.1)")
    ap.add_argument("--port", type=int,
                    default=int(os.environ.get("SIGNAL_PORT", DEFAULT_PORT)))
    ap.add_argument("--session-ttl", type=int, default=DEFAULT_SESSION_TTL_S,
                    help="session lifetime in seconds (default 600)")
    ap.add_argument("--tls-cert", default=None, help="TLS cert (direct wss)")
    ap.add_argument("--tls-key", default=None, help="TLS key (direct wss)")
    ap.add_argument("--allow-remote", action="store_true",
                    help="allow binding a non-localhost address (VPS use)")
    ap.add_argument("--turn-url", default=None,
                    help="coturn UDP URL (default env TURN_URL or "
                    "turn:turn.shopmartify.com:3478)")
    ap.add_argument("--turns-url", default=None,
                    help="coturn TLS/TCP URL (default env TURNS_URL or "
                    "turns:turn.shopmartify.com:5349?transport=tcp)")
    args = ap.parse_args(argv)
    try:
        return asyncio.run(_main_async(args))
    except KeyboardInterrupt:
        print("\nstopped", flush=True)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
