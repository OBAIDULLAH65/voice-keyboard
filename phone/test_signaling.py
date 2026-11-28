#!/usr/bin/env python3
"""Tests for signaling_server.py — voice-typing keyboard, phone-as-mic.

Runs the real server in-process on 127.0.0.1 and drives it with real
WebSocket clients. Scenarios:

1. Happy path: PC registers, phone joins with the right code, SDP and
   ICE flow BOTH ways, peer_joined reaches the PC, non-forwardable
   messages are dropped without killing the connection.
2. Wrong code: join with a bad code is closed 4401; after 5 strikes
   the session locks and the next join gets 4403.
3. Single-use code: a second join after a successful pairing gets 4405.
4. Expiry: a session past its TTL rejects join with 4404.
5. Unknown session: join for a never-registered id gets 4404.
6. Peer leaves: when the phone disconnects, the PC gets peer_left and
   the session is deleted (a re-join then gets 4404).
7. ICE servers in joined (PHONE-MIC.md §14): with TURN_SECRET set, a
   PC-provided Cloudflare entry is forwarded verbatim first and two
   server-minted coturn entries (turn: UDP + turns: TCP, one shared
   credential) are appended; the credential verifies (TURN REST HMAC).
8. No TURN anywhere: no secret + no PC entry -> joined carries an
   empty iceServers list and the server logs a warning saying so.

Usage:
  python test_signaling.py [--port 18766] [--ttl 600]
Exit 0 = all scenarios pass. Uses only stdlib + websockets + the
server module itself.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])

import websockets  # noqa: E402
from signaling_server import SignalingServer  # noqa: E402
from turn_credentials import verify as verify_turn  # noqa: E402

# Test-only TURN secret (never a real one): the main test server mints
# coturn fallback credentials from it; the second server gets "" and
# must warn + send an empty list. See PHONE-MIC.md §14.
TEST_TURN_SECRET = "test-secret-not-real-0123456789abcdef"
COTURN_URL = "turn:turn.shopmartify.com:3478"
COTURNS_URL = "turns:turn.shopmartify.com:5349?transport=tcp"
CLOUDFLARE_ENTRY = {
    "urls": ["turn:turn.cloudflare.com:3478?transport=udp"],
    "username": "cf-test-user", "credential": "cf-test-cred",
    "credentialType": "password"}


class _ListHandler(logging.Handler):
    """Capture log records in a list, for asserting on warnings."""

    def __init__(self):
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record):
        self.records.append(record)


def _logged(records, level, *needles) -> bool:
    return any(r.levelno >= level and all(n in r.getMessage() for n in needles)
               for r in records)

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = ""):
    RESULTS.append((name, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}", flush=True)


async def _recv(ws, timeout=5):
    return json.loads(await asyncio.wait_for(ws.recv(), timeout=timeout))


async def _expect_close(ws, code, name):
    try:
        await asyncio.wait_for(ws.recv(), timeout=5)
        check(name, False, "socket stayed open, expected close")
    except websockets.ConnectionClosed as e:
        check(name, e.code == code, f"close code {e.code} (want {code})")
    except asyncio.TimeoutError:
        check(name, False, "timed out waiting for close")


async def scenario_happy(url: str):
    """Register + join + SDP/ICE both ways + stray message dropped."""
    async with websockets.connect(url) as pc, \
            websockets.connect(url) as phone:
        await pc.send(json.dumps({"type": "register",
                                  "session_id": "sess-happy",
                                  "pairing_code": "123456"}))
        r = await _recv(pc)
        check("happy: register accepted",
              r.get("type") == "registered" and r.get("expires_in_s", 0) > 0,
              str(r))
        await phone.send(json.dumps({"type": "join",
                                     "session_id": "sess-happy",
                                     "pairing_code": "123456"}))
        r = await _recv(phone)
        check("happy: join accepted", r.get("type") == "joined", str(r))
        r = await _recv(pc)
        check("happy: PC sees peer_joined",
              r.get("type") == "peer_joined", str(r))

        offer = {"type": "sdp", "sdp": {"type": "offer", "sdp": "v=0 fake"}}
        await pc.send(json.dumps(offer))
        r = await _recv(phone)
        check("happy: SDP PC->phone forwarded", r == offer, str(r))
        answer = {"type": "sdp", "sdp": {"type": "answer", "sdp": "v=0 fake"}}
        await phone.send(json.dumps(answer))
        r = await _recv(pc)
        check("happy: SDP phone->PC forwarded", r == answer, str(r))
        ice = {"type": "ice", "candidate": {"candidate": "candidate:1 fake"}}
        await phone.send(json.dumps(ice))
        r = await _recv(pc)
        check("happy: ICE phone->PC forwarded", r == ice, str(r))

        # Stray message: dropped, connection stays up (ping proves it).
        await pc.send(json.dumps({"type": "audio", "data": "xxx"}))
        await pc.send(json.dumps({"type": "ping"}))
        r = await _recv(pc)
        check("happy: stray type dropped, ping still answered",
              r.get("type") == "pong", str(r))


async def scenario_wrong_code_lockout(url: str):
    """5 wrong codes -> lockout (4403 on the 5th, and on later joins)."""
    async with websockets.connect(url) as pc:
        await pc.send(json.dumps({"type": "register",
                                  "session_id": "sess-lock",
                                  "pairing_code": "654321"}))
        await _recv(pc)
        for i in range(1, 6):
            async with websockets.connect(url) as phone:
                await phone.send(json.dumps(
                    {"type": "join", "session_id": "sess-lock",
                     "pairing_code": "000000"}))
                try:
                    await asyncio.wait_for(phone.recv(), timeout=5)
                    check(f"lockout: attempt {i} closed", False, "stayed open")
                except websockets.ConnectionClosed as e:
                    want = 4403 if i == 5 else 4401
                    check(f"lockout: attempt {i} close {e.code}",
                          e.code == want, f"want {want}")
        # Even the RIGHT code is refused once locked.
        async with websockets.connect(url) as phone:
            await phone.send(json.dumps(
                {"type": "join", "session_id": "sess-lock",
                 "pairing_code": "654321"}))
            await _expect_close(phone, 4403, "lockout: right code after lock")


async def scenario_single_use(url: str):
    async with websockets.connect(url) as pc, \
            websockets.connect(url) as phone:
        await pc.send(json.dumps({"type": "register",
                                  "session_id": "sess-once",
                                  "pairing_code": "111111"}))
        await _recv(pc)
        await phone.send(json.dumps({"type": "join",
                                     "session_id": "sess-once",
                                     "pairing_code": "111111"}))
        await _recv(phone)
        await _recv(pc)  # peer_joined
        async with websockets.connect(url) as phone2:
            await phone2.send(json.dumps(
                {"type": "join", "session_id": "sess-once",
                 "pairing_code": "111111"}))
            await _expect_close(phone2, 4405, "single-use: second join")


async def scenario_unknown(url: str):
    async with websockets.connect(url) as phone:
        await phone.send(json.dumps({"type": "join",
                                     "session_id": "sess-never",
                                     "pairing_code": "123456"}))
        await _expect_close(phone, 4404, "unknown session -> 4404")


async def scenario_peer_left(url: str):
    async with websockets.connect(url) as pc:
        await pc.send(json.dumps({"type": "register",
                                  "session_id": "sess-left",
                                  "pairing_code": "222222"}))
        await _recv(pc)
        async with websockets.connect(url) as phone:
            await phone.send(json.dumps({"type": "join",
                                         "session_id": "sess-left",
                                         "pairing_code": "222222"}))
            await _recv(phone)
            await _recv(pc)  # peer_joined
        # phone context closed -> PC must get peer_left, session deleted.
        r = await _recv(pc)
        check("peer_left: PC notified", r.get("type") == "peer_left", str(r))
        async with websockets.connect(url) as phone2:
            await phone2.send(json.dumps(
                {"type": "join", "session_id": "sess-left",
                 "pairing_code": "222222"}))
            await _expect_close(phone2, 4404, "peer_left: session deleted")


async def scenario_ice_servers(url: str):
    """joined carries PC Cloudflare entry first, then minted coturn.

    The PC registers with its (fresh) Cloudflare TURN entry; the
    server must forward it verbatim and append two coturn entries
    (turn: UDP + turns: TCP) minted from TURN_SECRET with one shared
    credential. This is the chain that was broken before the fix:
    joined carried no iceServers at all (PHONE-MIC.md §14).
    """
    async with websockets.connect(url) as pc, \
            websockets.connect(url) as phone:
        await pc.send(json.dumps({"type": "register",
                                  "session_id": "sess-ice",
                                  "pairing_code": "123456",
                                  "ice_servers": [CLOUDFLARE_ENTRY]}))
        r = await _recv(pc)
        check("ice: register accepted",
              r.get("type") == "registered", str(r))
        await phone.send(json.dumps({"type": "join",
                                     "session_id": "sess-ice",
                                     "pairing_code": "123456"}))
        r = await _recv(phone)
        servers = r.get("iceServers")
        check("ice: joined carries iceServers",
              r.get("type") == "joined" and isinstance(servers, list),
              str(r))
        if not isinstance(servers, list):
            return
        check("ice: PC Cloudflare entry first, verbatim (urls list kept)",
              len(servers) >= 1 and servers[0] == CLOUDFLARE_ENTRY,
              str(servers[:1]))
        def _first_url(s):
            u = s.get("urls")
            if isinstance(u, list):
                return u[0] if u else ""
            return u or ""
        by_url = {_first_url(s): s for s in servers
                  if isinstance(s, dict)}
        coturn = by_url.get(COTURN_URL)
        coturns = by_url.get(COTURNS_URL)
        check("ice: coturn turn: entry appended",
              isinstance(coturn, dict), str(servers))
        check("ice: coturn turns: TCP entry appended",
              isinstance(coturns, dict), str(servers))
        if isinstance(coturn, dict) and isinstance(coturns, dict):
            check("ice: both coturn entries share one credential",
                  coturn.get("username") == coturns.get("username")
                  and coturn.get("credential") == coturns.get("credential")
                  and bool(coturn.get("username")), str(servers))
            check("ice: coturn credential verifies (TURN REST HMAC)",
                  verify_turn(TEST_TURN_SECRET, coturn["username"],
                              coturn["credential"]),
                  f"username={coturn.get('username')}")
        check("ice: order is PC first, coturn fallback after",
              len(servers) >= 3
              and servers[0] == CLOUDFLARE_ENTRY
              and servers[1].get("urls") == COTURN_URL
              and servers[2].get("urls") == COTURNS_URL,
              str([s.get("urls") for s in servers
                   if isinstance(s, dict)]))


async def scenario_no_turn(url: str, records):
    """No secret + no PC entry -> empty list and a logged warning."""
    before = len(records)
    async with websockets.connect(url) as pc, \
            websockets.connect(url) as phone:
        await pc.send(json.dumps({"type": "register",
                                  "session_id": "sess-noturn",
                                  "pairing_code": "123456"}))
        r = await _recv(pc)
        check("no-turn: register accepted",
              r.get("type") == "registered", str(r))
        await phone.send(json.dumps({"type": "join",
                                     "session_id": "sess-noturn",
                                     "pairing_code": "123456"}))
        r = await _recv(phone)
        check("no-turn: joined carries an (empty) iceServers list",
              r.get("type") == "joined"
              and r.get("iceServers") == [], str(r))
    fresh = records[before:]
    check("no-turn: warning logged that no fallback TURN is available",
          _logged(fresh, logging.WARNING, "sess-noturn", "no TURN_SECRET"),
          "; ".join(r.getMessage() for r in fresh
                    if r.levelno >= logging.WARNING) or "(no warnings)")
    check("no-turn: warning logged that the list is empty",
          _logged(fresh, logging.WARNING, "sess-noturn", "EMPTY iceServers"),
          "; ".join(r.getMessage() for r in fresh
                    if r.levelno >= logging.WARNING) or "(no warnings)")


async def scenario_expiry(url: str, ttl: int):
    """Needs a short-TTL server (run with --ttl 2 for this scenario)."""
    if ttl > 5:
        check("expiry: skipped (needs --ttl <= 5)", True,
              f"server TTL is {ttl}s")
        return
    async with websockets.connect(url) as pc:
        await pc.send(json.dumps({"type": "register",
                                  "session_id": "sess-exp",
                                  "pairing_code": "333333"}))
        await _recv(pc)
        await asyncio.sleep(ttl + 1)
        async with websockets.connect(url) as phone:
            await phone.send(json.dumps(
                {"type": "join", "session_id": "sess-exp",
                 "pairing_code": "333333"}))
            await _expect_close(phone, 4404, "expiry: join after TTL")


async def main() -> int:
    ap = argparse.ArgumentParser(description="Signaling server tests")
    ap.add_argument("--port", type=int, default=18766)
    ap.add_argument("--ttl", type=int, default=600)
    args = ap.parse_args()

    # Log capture: the no-turn scenario asserts on warnings.
    handler = _ListHandler()
    test_log = logging.getLogger("signaling-test")
    test_log.setLevel(logging.INFO)
    test_log.addHandler(handler)
    test_log.propagate = False

    server = SignalingServer(host="127.0.0.1", port=args.port,
                             session_ttl_s=args.ttl, log=test_log,
                             turn_secret=TEST_TURN_SECRET)
    # Second server on the next port, explicitly WITHOUT a secret: its
    # joins must warn and send an empty iceServers list.
    no_turn_server = SignalingServer(host="127.0.0.1", port=args.port + 1,
                                     session_ttl_s=args.ttl, log=test_log,
                                     turn_secret="")
    await server.start()
    await no_turn_server.start()
    url = f"ws://127.0.0.1:{args.port}"
    no_turn_url = f"ws://127.0.0.1:{args.port + 1}"
    try:
        await scenario_happy(url)
        await scenario_ice_servers(url)
        await scenario_no_turn(no_turn_url, handler.records)
        await scenario_wrong_code_lockout(url)
        await scenario_single_use(url)
        await scenario_unknown(url)
        await scenario_peer_left(url)
        await scenario_expiry(url, args.ttl)
    finally:
        await server.stop()
        await no_turn_server.stop()

    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} signaling checks passed",
          flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
