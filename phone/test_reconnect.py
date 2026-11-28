#!/usr/bin/env python3
"""Relay drop-and-reconnect test — voice-typing keyboard, phone-as-mic.

Drives the HARDENED relay_server.py (single-use codes file +
per-session outputs) over a real network interface (the VM's LAN IP,
not 127.0.0.1), as a simulated phone:

1. Write two single-use codes to a codes file; start the relay on
   --host <LAN IP> --codes-file <file> --per-session-out.
2. Client A connects with code 1, streams the first 5 s of the test
   wav, then drops the socket WITHOUT sending {"type": "stop"}
   (simulates the phone losing signal mid-sentence).
3. Assert code 1 was consumed (gone from the codes file) and the
   partial wav holds exactly the 5 s streamed.
4. Client B reconnects with code 2 (a FRESH code) and streams the FULL
   wav to completion; assert the server confirms all 465,176 samples
   and the received wav is SHA-256 byte-identical to the source.
5. Wrong-code rejection (separate server instance, so its lockout
   cannot poison this one): 5 wrong codes -> the 5th is closed 4403
   (lockout), and a 6th attempt from the same IP is closed 4403 at once.

Usage:
  python test_reconnect.py --host 198.19.0.2 --port 18765 \
      --wav ../../hidden_files/test-audio-16k.wav [--workdir /tmp/...]
Exit 0 = all checks pass. Stdlib + websockets only.
"""

from __future__ import annotations

import argparse
import asyncio
import glob
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import wave

import websockets

SAMPLE_RATE = 16000
CHUNK_SAMPLES = 320
CHUNK_BYTES = CHUNK_SAMPLES * 2
PARTIAL_SECONDS = 5
PARTIAL_SAMPLES = PARTIAL_SECONDS * SAMPLE_RATE


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def pcm_sha256(wav_path: str) -> tuple[str, int]:
    """SHA-256 of the raw PCM payload (not the wav header)."""
    with wave.open(wav_path, "rb") as w:
        pcm = w.readframes(w.getnframes())
    return hashlib.sha256(pcm).hexdigest(), len(pcm) // 2


async def stream_partial(url: str, code: str, pcm: bytes, samples: int):
    """Stream the first ``samples`` then drop the socket (no stop)."""
    async with websockets.connect(url, max_size=None) as ws:
        await ws.send(json.dumps({
            "type": "hello", "pairing_code": code,
            "sample_rate": SAMPLE_RATE, "channels": 1, "format": "pcm16",
            "device": "test_reconnect (simulated phone, drop)"}))
        reply = json.loads(await ws.recv())
        assert reply.get("type") == "ready", reply
        sent = 0
        for off in range(0, samples * 2, CHUNK_BYTES):
            await ws.send(pcm[off:off + CHUNK_BYTES])
            sent += CHUNK_BYTES // 2
        # Drop: exit the context WITHOUT stop — the socket just closes.
        return sent


async def stream_full(url: str, code: str, pcm: bytes) -> dict:
    """Stream the whole wav, send stop, return the server's done message."""
    async with websockets.connect(url, max_size=None) as ws:
        await ws.send(json.dumps({
            "type": "hello", "pairing_code": code,
            "sample_rate": SAMPLE_RATE, "channels": 1, "format": "pcm16",
            "device": "test_reconnect (simulated phone, reconnect)"}))
        reply = json.loads(await ws.recv())
        assert reply.get("type") == "ready", reply
        for off in range(0, len(pcm), CHUNK_BYTES):
            await ws.send(pcm[off:off + CHUNK_BYTES])
        await ws.send(json.dumps({"type": "stop"}))
        return json.loads(await ws.recv())


async def wrong_code_attempt(url: str, code: str) -> int | None:
    """One bad hello; returns the close code (None if socket stayed open)."""
    try:
        async with websockets.connect(url, max_size=None) as ws:
            await ws.send(json.dumps({
                "type": "hello", "pairing_code": code,
                "sample_rate": SAMPLE_RATE, "channels": 1, "format": "pcm16",
                "device": "test_reconnect (wrong code)"}))
            await ws.recv()
            return None
    except websockets.ConnectionClosed as e:
        return e.code


def start_relay(python: str, host: str, port: int, out: str,
                extra: list[str], workdir: str) -> subprocess.Popen:
    cmd = [python, "relay_server.py", "--host", host, "--port", str(port),
           "--out", out, *extra]
    proc = subprocess.Popen(cmd, cwd=os.path.dirname(os.path.abspath(__file__)),
                            stdout=open(os.path.join(workdir, f"relay-{port}.log"), "w"),
                            stderr=subprocess.STDOUT, text=True)
    return proc


def wait_port(host: str, port: int, timeout: float = 10) -> bool:
    import socket
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=1):
                return True
        except OSError:
            time.sleep(0.2)
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description="Relay drop-and-reconnect test")
    ap.add_argument("--host", required=True, help="LAN IP, NOT 127.0.0.1")
    ap.add_argument("--allow-localhost", action="store_true",
                    help="permit 127.0.0.1 (sandboxed runs only: this VM "
                         "blocks every non-loopback path — see "
                         "VERIFICATION-2026-11-28.md §5)")
    ap.add_argument("--port", type=int, default=18765)
    ap.add_argument("--wav", default="../../hidden_files/test-audio-16k.wav")
    ap.add_argument("--workdir", default=None)
    args = ap.parse_args()

    if args.host in ("127.0.0.1", "localhost") and not args.allow_localhost:
        print("ERROR: --host must be a real network interface (not localhost)",
              file=sys.stderr)
        return 2
    workdir = args.workdir or tempfile.mkdtemp(prefix="phone-mic-reconnect-")
    os.makedirs(workdir, exist_ok=True)
    python = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          ".venv", "bin", "python")
    here = os.path.dirname(os.path.abspath(__file__))

    with wave.open(args.wav, "rb") as w:
        assert w.getnchannels() == 1 and w.getframerate() == 16000
        pcm = w.readframes(w.getnframes())
    total_samples = len(pcm) // 2
    src_sha, _ = pcm_sha256(args.wav)
    print(f"source: {total_samples} samples, sha256 {src_sha[:16]}…", flush=True)

    ok = True

    def check(name: str, cond: bool, detail: str = ""):
        nonlocal ok
        ok = ok and cond
        print(f"{'PASS' if cond else 'FAIL'}  {name}  {detail}", flush=True)

    # --- main server: single-use codes + per-session outputs -----------
    codes_file = os.path.join(workdir, "codes.json")
    with open(codes_file, "w", encoding="utf-8") as f:
        json.dump({"111111": None, "222222": None}, f)
    out = os.path.join(workdir, "received.wav")
    proc = start_relay(python, args.host, args.port, out,
                       ["--codes-file", codes_file, "--per-session-out"],
                       workdir)
    try:
        if not wait_port(args.host, args.port):
            print("FAIL  relay did not start (see relay log)", flush=True)
            return 1
        url = f"ws://{args.host}:{args.port}"

        sent = asyncio.run(stream_partial(url, "111111", pcm, PARTIAL_SAMPLES))
        check("drop: partial stream sent", sent == PARTIAL_SAMPLES,
              f"{sent} samples")
        time.sleep(0.5)  # let the server finalise the partial wav
        with open(codes_file, encoding="utf-8") as f:
            remaining = json.load(f)
        check("drop: code 111111 consumed (single-use)",
              "111111" not in remaining, str(remaining))

        done = asyncio.run(stream_full(url, "222222", pcm))
        check("reconnect: server confirms full stream",
              done.get("type") == "done" and done.get("frames") == total_samples,
              str(done))
        time.sleep(0.3)
        got_files = sorted(glob.glob(os.path.join(workdir, "received-*.wav")))
        check("reconnect: two per-session wavs exist",
              len(got_files) == 2, str([os.path.basename(p) for p in got_files]))
        if len(got_files) == 2:
            # Order by mtime: first = partial, second = full.
            got_files.sort(key=os.path.getmtime)
            _, n_partial = pcm_sha256(got_files[0])
            sha_full, n_full = pcm_sha256(got_files[1])
            check("reconnect: partial wav holds exactly 5 s",
                  n_partial == PARTIAL_SAMPLES, f"{n_partial} samples")
            check("reconnect: full wav SHA-256 byte-identical",
                  sha_full == src_sha and n_full == total_samples,
                  f"{n_full} samples, sha {sha_full[:16]}…")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

    # --- lockout server: 5 wrong codes -> 4403, 6th at once ------------
    lock_port = args.port + 1
    lock_out = os.path.join(workdir, "lock.wav")
    proc2 = start_relay(python, args.host, lock_port, lock_out,
                        ["--code", "123456"], workdir)
    try:
        if not wait_port(args.host, lock_port):
            print("FAIL  lockout relay did not start", flush=True)
            return 1
        lock_url = f"ws://{args.host}:{lock_port}"
        codes = [asyncio.run(wrong_code_attempt(lock_url, "999999"))
                 for _ in range(6)]
        check("lockout: attempts 1-4 closed 4001, 5th-6th closed 4403",
              codes == [4001, 4001, 4001, 4001, 4403, 4403], str(codes))
    finally:
        proc2.terminate()
        try:
            proc2.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc2.kill()

    print(f"\nworkdir: {workdir}", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
