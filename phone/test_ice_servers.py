#!/usr/bin/env python3
"""Tests for webrtc_pc.build_ice_servers / ice_servers_to_json.

The Android contract (android/README-BUILD.md §6) allows ``urls`` as
either a string or a list, and the PC side must not crash on either
shape — this is what broke the mobile-data call before the §14 fix
(the server sent no iceServers at all; the PC side must also survive
whatever shape arrives). Checks:

1. A string ``urls`` stays a string; a list ``urls`` stays a list.
2. A legacy singular ``"url"`` key is accepted.
3. Entries with no usable URL are skipped (with a warning), not fatal.
4. Non-dict entries are skipped, not fatal.
5. Round-trip: build -> ice_servers_to_json reproduces the entries
   (username / credential survive; ``urls`` shape survives).
6. Wire check: PhoneMicReceiver.connect() sends its ice_servers in
   its `register` message to a stub signaling server (the PC half of
   the §14 chain — the server test covers the other half).

Usage:
  ../.venv-webrtc/bin/python test_ice_servers.py
  (or any venv with aiortc installed). Exit 0 = all checks pass.
"""

from __future__ import annotations

import asyncio
import json
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])

import websockets  # noqa: E402
from websockets.asyncio.server import serve  # noqa: E402
from webrtc_pc import (  # noqa: E402
    PhoneMicReceiver, build_ice_servers, ice_servers_to_json)

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = ""):
    RESULTS.append((name, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}", flush=True)


async def _wire_check() -> None:
    """Stub signaling server: capture register, then close mid-handshake.

    The stub replies registered + peer_joined, reads the SDP offer the
    PC then sends, and closes — connect() treats the close as the
    phone leaving and returns. Only the register content is asserted.
    """
    seen: dict = {}

    async def handler(ws):
        raw = await asyncio.wait_for(ws.recv(), timeout=5)
        seen["register"] = json.loads(raw)
        await ws.send(json.dumps({"type": "registered",
                                  "session_id": "sess-wire",
                                  "expires_in_s": 600}))
        await ws.send(json.dumps({"type": "peer_joined",
                                  "session_id": "sess-wire"}))
        # The PC now sends its SDP offer; read it, then close.
        # (createOffer takes ~5 s on this VM — aiortc ICE/DTLS setup —
        # so the timeout must be generous; a tight one flakes.)
        raw = await asyncio.wait_for(ws.recv(), timeout=30)
        seen["sdp"] = json.loads(raw)
        await ws.close()

    server = await serve(handler, "127.0.0.1", 18768, max_size=64 * 1024)
    try:
        rx = PhoneMicReceiver(ice_servers=build_ice_servers([
            {"urls": "turn:turn.cloudflare.com:3478?transport=udp",
             "username": "cf-user", "credential": "cf-pass"},
            {"urls": ["turn:turn.shopmartify.com:3478"],
             "username": "1790000000", "credential": "hmac-pass"},
        ]))
        await asyncio.wait_for(
            rx.connect("ws://127.0.0.1:18768", "sess-wire", "123456"),
            timeout=40)
    finally:
        server.close()
        await server.wait_closed()

    reg = seen.get("register", {})
    check("wire: register is sent",
          reg.get("type") == "register", str(reg))
    ice = reg.get("ice_servers")
    check("wire: register carries ice_servers",
          isinstance(ice, list) and len(ice) == 2, str(ice))
    if isinstance(ice, list) and len(ice) == 2:
        check("wire: Cloudflare entry first, string urls kept",
              ice[0] == {"urls": "turn:turn.cloudflare.com:3478?transport=udp",
                         "username": "cf-user", "credential": "cf-pass"},
              str(ice[0]))
        check("wire: coturn entry second, list urls kept",
              ice[1] == {"urls": ["turn:turn.shopmartify.com:3478"],
                         "username": "1790000000",
                         "credential": "hmac-pass"},
              str(ice[1]))
    check("wire: PC sends an SDP offer after peer_joined",
          seen.get("sdp", {}).get("type") == "sdp",
          str(seen.get("sdp")))


def main() -> int:
    servers = build_ice_servers([
        {"urls": "turn:turn.cloudflare.com:3478?transport=udp",
         "username": "cf-user", "credential": "cf-pass"},
        {"urls": ["turn:turn.shopmartify.com:3478",
                  "turns:turn.shopmartify.com:5349?transport=tcp"],
         "username": "1790000000", "credential": "hmac-pass"},
        {"url": "stun:stun.example.com:3478"},   # legacy singular, no auth
        {"urls": ""},                            # malformed: dropped
        {"username": "no-urls"},                 # malformed: dropped
        "not-a-dict",                            # malformed: dropped
        {"urls": ["turn:a.example.com:3478", "", 42, None]},
    ])
    check("count: 4 usable entries kept, 3 malformed dropped",
          len(servers) == 4, f"got {len(servers)}")
    if len(servers) == 4:
        check("string urls stays a string",
              servers[0].urls == "turn:turn.cloudflare.com:3478?transport=udp",
              repr(servers[0].urls))
        check("string urls keeps username/credential",
              servers[0].username == "cf-user"
              and servers[0].credential == "cf-pass", "")
        check("list urls stays a list",
              servers[1].urls == ["turn:turn.shopmartify.com:3478",
                                  "turns:turn.shopmartify.com:5349?transport=tcp"],
              repr(servers[1].urls))
        check("legacy singular url accepted",
              servers[2].urls == "stun:stun.example.com:3478",
              repr(servers[2].urls))
        check("STUN entry without auth has no username/credential",
              servers[2].username is None
              and servers[2].credential is None, "")
        check("list with junk items keeps only real URL strings (list kept)",
              servers[3].urls == ["turn:a.example.com:3478"],
              repr(servers[3].urls))

    back = ice_servers_to_json(servers)
    check("round-trip keeps entry count", len(back) == len(servers),
          f"{len(back)} vs {len(servers)}")
    if len(back) >= 2:
        check("round-trip: Cloudflare entry identical",
              back[0] == {"urls": "turn:turn.cloudflare.com:3478?transport=udp",
                          "username": "cf-user", "credential": "cf-pass"},
              str(back[0]))
        check("round-trip: list urls identical",
              back[1]["urls"] == ["turn:turn.shopmartify.com:3478",
                                  "turns:turn.shopmartify.com:5349?transport=tcp"],
              str(back[1]))
    check("empty input -> empty list, no crash",
          build_ice_servers([]) == []
          and build_ice_servers(None) == [], "")

    try:
        asyncio.run(_wire_check())
    except Exception as exc:  # stub/connect failure — record, don't crash
        check("wire: register carries ice_servers", False, f"error: {exc!r}")

    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} ice-server checks passed",
          flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
