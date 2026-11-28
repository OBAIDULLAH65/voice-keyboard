#!/usr/bin/env python3
"""
Phone-as-microphone relay server (PROTOTYPE) — voice-typing keyboard, Track 5.

What this is
------------
A minimal WebSocket server that accepts a PCM16 16 kHz mono audio stream
from a client (the phone companion app, or the test client in this folder)
and writes it to a .wav file. It proves the *audio ingest contract* the
transcription engine needs: raw PCM16 @ 16 kHz frames arriving over the
internet, in order, intact.

What this is NOT
----------------
* Not the production transport. Production uses WebRTC (Opus over UDP)
  with Cloudflare TURN + self-hosted coturn fallback — see PHONE-MIC.md.
  WebRTC needs a browser-grade stack and a real phone to verify; this
  prototype validates the piece that runs on the PC either way: framed
  PCM16 16 kHz audio arriving over a socket and landing in a wav / in the
  engine's audio buffer, sample-for-sample.
* Not a public relay. It binds localhost by default and requires a pairing
  code (see --code). The production relay never accepts an unauthenticated
  stream — pairing code + per-session token, PHONE-MIC.md §5.

Protocol (WebSocket, one connection = one phone session)
--------------------------------------------------------
Client -> server (text JSON):
  {"type": "hello", "pairing_code": "123456",
   "sample_rate": 16000, "channels": 1, "format": "pcm16",
   "device": "Pixel 8"}
  Server replies {"type": "ready", "session_id": "<uuid>"} or closes
  with code 4001 (bad pairing code) / 4002 (bad audio format).

Client -> server (binary):
  Raw PCM16 little-endian mono frames, 16 kHz. Recommended chunk: 20 ms
  (320 samples = 640 bytes). Any chunk size is accepted; bytes are
  appended in arrival order.

Client -> server (text JSON):
  {"type": "stop"}   — end of stream; server finalises the wav and replies
  {"type": "done", "frames": N, "bytes": B, "duration_s": D, "file": PATH}

Server -> client (text JSON):
  {"type": "error", "message": "..."} on protocol errors.

Usage
-----
  python relay_server.py [--host 127.0.0.1] [--port 8765]
                         [--out received.wav] [--code 123456]
  Pairing code may also come from env PHONE_MIC_CODE.

Dependencies: websockets (pip install websockets). Python >= 3.10.

Hardening (2026-11-28, Track B — wire protocol UNCHANGED, so
``test_client.py`` and the §7 verification still pass verbatim):
* 5-strike lockout per source IP (10 min) on wrong pairing codes.
* Session TTL: a stream is closed 10 minutes after its hello.
* ``--codes-file``: JSON ``{"CODE": <expiry epoch or null>}`` reloaded
  on every connection; a code is single-use (consumed on a successful
  hello, file rewritten). ``--code`` remains the simple static path.
* ``--per-session-out``: each session writes its own wav
  (``<out-stem>-<session8>.wav``) instead of sharing one file — the
  drop-and-reconnect test needs two streams, two files.
"""

import argparse
import asyncio
import json
import os
import sys
import time
import uuid
import wave

try:
    import websockets
except ImportError:  # pragma: no cover
    sys.exit("websockets is not installed. Run: pip install websockets")

SAMPLE_RATE = 16000
CHANNELS = 1
SAMPLE_WIDTH = 2  # 16-bit
CHUNK_MS = 20

SESSION_TTL_S = 600       # 10-minute session expiry (PHONE-MIC.md §2)
MAX_FAILED_ATTEMPTS = 5   # 5-strike lockout (PHONE-MIC.md §6)
LOCKOUT_S = 600           # lockout duration per source IP

# ip -> {"failures": int, "locked_until": float}; process-local, and
# deliberately NOT persisted: a restart clears lockouts (fail-open on
# restart is the safe trade for a single-user relay; the 5-strike
# window is what stops online guessing).
_failed_by_ip: dict[str, dict] = {}


def _load_codes(codes_file: str | None) -> dict:
    """Load the single-use codes file ({} if absent/unreadable)."""
    if not codes_file or not os.path.isfile(codes_file):
        return {}
    try:
        with open(codes_file, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def _save_codes(codes_file: str, codes: dict) -> None:
    tmp = codes_file + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(codes, f)
    os.replace(tmp, codes_file)


def _check_code(code: str, pairing_code: str,
                codes_file: str | None) -> bool:
    """True if ``code`` is valid. Consumes single-use codes on success.

    Static ``--code`` path: plain equality. ``--codes-file`` path: the
    code must be present, unexpired (expiry epoch or null = never), and
    is deleted from the file on first successful use.
    """
    if codes_file:
        codes = _load_codes(codes_file)
        if code not in codes:
            return False
        expiry = codes[code]
        if expiry is not None and time.time() > float(expiry):
            return False
        del codes[code]
        _save_codes(codes_file, codes)
        return True
    return code == pairing_code


def _ip_locked(ip: str) -> bool:
    rec = _failed_by_ip.get(ip)
    return bool(rec and rec["locked_until"] > time.monotonic())


def _record_failure(ip: str) -> bool:
    """Record a wrong code from ``ip``. Returns True if now locked."""
    rec = _failed_by_ip.setdefault(ip, {"failures": 0, "locked_until": 0.0})
    rec["failures"] += 1
    if rec["failures"] >= MAX_FAILED_ATTEMPTS:
        rec["locked_until"] = time.monotonic() + LOCKOUT_S
        rec["failures"] = 0
        return True
    return False


async def handle_client(websocket, out_path: str, pairing_code: str,
                        codes_file: str | None = None,
                        per_session_out: bool = False):
    peer = websocket.remote_address
    ip = peer[0] if peer else "unknown"
    session_id = str(uuid.uuid4())[:8]
    print(f"[{session_id}] connection from {peer}", flush=True)

    wav = None
    frames = 0
    total_bytes = 0
    counts = [0, 0]  # [frames, total_bytes] — survives wait_for timeout
    try:
        # --- 1. hello / pairing handshake -------------------------------
        raw = await asyncio.wait_for(websocket.recv(), timeout=10)
        if not isinstance(raw, str):
            await websocket.close(4002, "first message must be JSON hello")
            return
        try:
            hello = json.loads(raw)
        except json.JSONDecodeError:
            await websocket.close(4002, "first message is not valid JSON")
            return

        if hello.get("type") != "hello":
            await websocket.close(4002, "first message must be type=hello")
            return
        if _ip_locked(ip):
            print(f"[{session_id}] REJECTED: locked IP {ip}", flush=True)
            await websocket.close(4403, "too many failed attempts")
            return
        if not _check_code(str(hello.get("pairing_code", "")),
                           pairing_code, codes_file):
            print(f"[{session_id}] REJECTED: wrong pairing code from {peer}",
                  flush=True)
            if _record_failure(ip):
                print(f"[{session_id}] IP {ip} LOCKED for {LOCKOUT_S}s "
                      f"after {MAX_FAILED_ATTEMPTS} failures", flush=True)
                await websocket.close(4403, "too many failed attempts")
            else:
                await websocket.close(4001, "bad pairing code")
            return
        if (hello.get("sample_rate") != SAMPLE_RATE
                or hello.get("channels") != CHANNELS
                or hello.get("format") != "pcm16"):
            await websocket.close(
                4002, "only pcm16 mono 16000 Hz is accepted by this prototype")
            return

        device = hello.get("device", "unknown")
        print(f"[{session_id}] paired device={device} "
              f"({SAMPLE_RATE} Hz mono PCM16)", flush=True)

        if per_session_out:
            stem, ext = os.path.splitext(out_path)
            out_path = f"{stem}-{session_id}{ext or '.wav'}"
        wav = wave.open(out_path, "wb")
        wav.setnchannels(CHANNELS)
        wav.setsampwidth(SAMPLE_WIDTH)
        wav.setframerate(SAMPLE_RATE)

        await websocket.send(json.dumps({"type": "ready",
                                         "session_id": session_id}))

        # --- 2. audio frames (bounded by the session TTL) ---------------
        try:
            await asyncio.wait_for(_audio_loop(websocket, wav, counts),
                                   timeout=SESSION_TTL_S)
        except asyncio.TimeoutError:
            print(f"[{session_id}] session TTL ({SESSION_TTL_S}s) reached",
                  flush=True)
        frames, total_bytes = counts
        duration = frames / SAMPLE_RATE
        print(f"[{session_id}] done: {frames} samples, {total_bytes} bytes, "
              f"{duration:.3f} s -> {out_path}", flush=True)
        try:
            await websocket.send(json.dumps({
                "type": "done", "frames": frames, "bytes": total_bytes,
                "duration_s": round(duration, 3), "file": out_path}))
        except websockets.ConnectionClosed:
            pass
    except asyncio.TimeoutError:
        print(f"[{session_id}] timeout waiting for hello", flush=True)
    except websockets.ConnectionClosed as e:
        frames, total_bytes = counts
        print(f"[{session_id}] connection closed ({e.code} {e.reason}) — "
              f"kept {frames} samples so far", flush=True)
    finally:
        if wav is not None:
            wav.close()


async def _audio_loop(websocket, wav, counts):
    """Consume binary frames until {"type": "stop"} or disconnect.

    ``counts`` is a [frames, total_bytes] list updated in place, so the
    caller can finalise the wav even when the loop ends by timeout
    (``wait_for`` cancels the coroutine — a return value would be lost).
    """
    async for msg in websocket:
        if isinstance(msg, str):
            try:
                ctrl = json.loads(msg)
            except json.JSONDecodeError:
                continue
            if ctrl.get("type") == "stop":
                break
            continue
        # binary audio frame
        if len(msg) % 2 != 0:
            print(f"WARNING: odd-length frame ({len(msg)} bytes) — "
                  f"dropping last byte", flush=True)
            msg = msg[:-1]
        wav.writeframes(msg)
        counts[0] += len(msg) // 2
        counts[1] += len(msg)


async def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[2])
    ap.add_argument("--host", default="127.0.0.1",
                    help="bind address (default 127.0.0.1; use 0.0.0.0 only "
                         "behind a firewall / on the VPS relay)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--out", default="received.wav",
                    help="wav file to write the received stream to")
    ap.add_argument("--code", default=os.environ.get("PHONE_MIC_CODE"),
                    help="pairing code (default: env PHONE_MIC_CODE or "
                         "000000 for local dev)")
    ap.add_argument("--codes-file", default=None,
                    help="JSON file of single-use codes "
                         '{"CODE": <expiry epoch or null>}; overrides --code')
    ap.add_argument("--per-session-out", action="store_true",
                    help="write each session to <out-stem>-<session8>.wav")
    args = ap.parse_args()

    code = args.code or "000000"
    if code == "000000" and not args.codes_file:
        print("WARNING: using default dev pairing code 000000 — "
              "set --code / PHONE_MIC_CODE for anything beyond local tests",
              file=sys.stderr, flush=True)

    print(f"phone-mic relay listening on ws://{args.host}:{args.port} "
          f"(out: {args.out}, codes: "
          f"{'file ' + args.codes_file if args.codes_file else 'static'}, "
          f"TTL {SESSION_TTL_S}s, lockout {MAX_FAILED_ATTEMPTS} strikes)",
          flush=True)
    async with websockets.serve(
            lambda ws: handle_client(ws, args.out, code,
                                     codes_file=args.codes_file,
                                     per_session_out=args.per_session_out),
            args.host, args.port):
        await asyncio.Future()  # run forever


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nstopped", flush=True)
