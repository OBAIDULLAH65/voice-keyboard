#!/usr/bin/env python3
"""TURN REST credential minting — voice-typing keyboard, phone-as-mic (Track B).

Implements the TURN REST API scheme (PHONE-MIC.md §6), which both relays
in this project speak:

    username = <expiry unix timestamp>          (e.g. 1790000000)
    password = base64( HMAC-SHA1( shared_secret, username ) )

* coturn honours it natively with ``static-auth-secret`` (see
  ``coturn.conf.example``) — no user database, no long-lived password.
* Cloudflare TURN issues equivalent short-lived credentials from its
  dashboard/API; the *format* a client puts in ``iceServers`` is the
  same ``{urls, username, credential}`` triple, so one minting function
  serves both relays. Cloudflare's own API is the source of its
  credentials — this module mints the coturn side, and documents the
  Cloudflare side in DEPLOY.md. Do NOT paste a Cloudflare API token here.

Credentials are minted per pairing session, valid ~1 hour (default
3600 s), and useless after expiry. The shared secret lives ONLY on the
server that mints (VPS env var / systemd EnvironmentFile) and in
coturn's config — never in the PC app, never in the phone app, never
in git.

Usage:
    from turn_credentials import mint, verify
    creds = mint(shared_secret, ttl_s=3600)
    # -> {"username": "1790000000", "password": "base64...", "expires_at": ...}
    ice = to_ice_server("turn:turn.shopmartify.com:3478", creds)

CLI (prints one JSON credential — pipe it, never commit it):
    python turn_credentials.py --secret "$TURN_SECRET" [--ttl 3600]
    python turn_credentials.py --secret "$TURN_SECRET" --verify USER:PASS

Dependencies: Python stdlib only.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import sys
import time

__all__ = ["mint", "verify", "to_ice_server", "DEFAULT_TTL_S"]

DEFAULT_TTL_S = 3600  # 1 hour, per PHONE-MIC.md §6


def mint(shared_secret: str, ttl_s: int = DEFAULT_TTL_S,
         now: float | None = None) -> dict:
    """Mint one short-lived TURN credential.

    Args:
        shared_secret: The coturn ``static-auth-secret`` (or the secret
            the minting server shares with coturn). Never empty.
        ttl_s: Lifetime in seconds (default 3600). Keep it short: a
            leaked credential dies within the hour.
        now: Unix time to base expiry on (tests only; defaults to time.time()).

    Returns:
        {"username": "<expiry epoch>", "password": "<base64 hmac-sha1>",
         "expires_at": <epoch>, "ttl_s": <ttl>}
    """
    if not shared_secret:
        raise ValueError("shared_secret is required (coturn static-auth-secret)")
    if ttl_s <= 0:
        raise ValueError(f"ttl_s must be positive, got {ttl_s}")
    expiry = int((now if now is not None else time.time()) + ttl_s)
    username = str(expiry)
    digest = hmac.new(shared_secret.encode("utf-8"),
                      username.encode("utf-8"),
                      hashlib.sha1).digest()
    password = base64.b64encode(digest).decode("ascii")
    return {"username": username, "password": password,
            "expires_at": expiry, "ttl_s": ttl_s}


def verify(shared_secret: str, username: str, password: str,
           now: float | None = None) -> bool:
    """Check a TURN REST credential against the shared secret.

    Mirrors what coturn does on ALLOCATE: username must be a future
    expiry timestamp and the password must be the matching HMAC-SHA1.
    Uses constant-time comparison. This is a local check for tests and
    for the signaling server to sanity-check minted credentials — coturn
    itself is the authority at runtime.
    """
    if not shared_secret or not username or not password:
        return False
    try:
        expiry = int(username)
    except ValueError:
        return False
    t = now if now is not None else time.time()
    if expiry <= t:
        return False  # expired
    digest = hmac.new(shared_secret.encode("utf-8"),
                      username.encode("utf-8"),
                      hashlib.sha1).digest()
    expected = base64.b64encode(digest).decode("ascii")
    return hmac.compare_digest(expected, password)


def to_ice_server(url: str, creds: dict, realm: str = "turn") -> dict:
    """Build one WebRTC ``iceServers`` entry from a minted credential.

    Args:
        url: TURN URL, e.g. ``"turn:turn.example.com:3478"`` or
            ``"turns:turn.example.com:5349?transport=tcp"``.
        creds: A dict from :func:`mint`.
        realm: Unused by the client; kept for coturn config parity.
    """
    return {"urls": url, "username": creds["username"],
            "credential": creds["password"], "credentialType": "password"}


def _cli() -> int:
    ap = argparse.ArgumentParser(description="Mint a TURN REST credential")
    ap.add_argument("--secret", default=os.environ.get("TURN_SECRET"),
                    help="shared secret (or env TURN_SECRET)")
    ap.add_argument("--ttl", type=int, default=DEFAULT_TTL_S,
                    help="lifetime in seconds (default 3600)")
    ap.add_argument("--verify", metavar="USER:PASS",
                    help="verify a credential instead of minting one")
    args = ap.parse_args()

    if not args.secret:
        print("ERROR: no shared secret — pass --secret or set TURN_SECRET",
              file=sys.stderr)
        return 2
    if args.verify:
        try:
            user, password = args.verify.split(":", 1)
        except ValueError:
            print("ERROR: --verify needs USER:PASS", file=sys.stderr)
            return 2
        ok = verify(args.secret, user, password)
        print(json.dumps({"valid": ok, "username": user}))
        return 0 if ok else 1
    print(json.dumps(mint(args.secret, ttl_s=args.ttl)))
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
