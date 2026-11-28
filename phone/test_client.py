#!/usr/bin/env python3
"""
Phone-as-microphone test client (PROTOTYPE) — voice-typing keyboard, Track 5.

Streams a local PCM16 16 kHz mono .wav file to relay_server.py over
WebSocket, in 20 ms chunks (320 samples = 640 bytes), exactly as the
Android companion app will stream live microphone audio (after Opus
encode on the phone / Opus decode on the PC — see PHONE-MIC.md §3).

Usage
-----
  python test_client.py [--url ws://127.0.0.1:8765]
                        [--wav ../../hidden_files/test-audio-16k.wav]
                        [--code 123456] [--realtime]

  --realtime  pace chunks at wall-clock speed (20 ms per chunk), like a
              live microphone. Without it, chunks are sent as fast as the
              socket takes them (still in order, still the same bytes).

Exit code 0 + "STREAM OK" means the server confirmed the exact frame
count we sent. Compare the wav files afterwards:

  python -c "import wave; ..."
  # or: cmp <(sox ...) — simplest check is the duration/sample count
  # printed by both sides (see PHONE-MIC.md §7 verification evidence).

Dependencies: websockets (pip install websockets). Python >= 3.10.
"""

import argparse
import asyncio
import json
import sys
import time
import wave

try:
    import websockets
except ImportError:  # pragma: no cover
    sys.exit("websockets is not installed. Run: pip install websockets")

SAMPLE_RATE = 16000
CHUNK_SAMPLES = 320          # 20 ms @ 16 kHz
CHUNK_BYTES = CHUNK_SAMPLES * 2


async def main():
    ap = argparse.ArgumentParser(description="Stream a wav to the relay server")
    ap.add_argument("--url", default="ws://127.0.0.1:8765")
    ap.add_argument("--wav",
                    default="../../hidden_files/test-audio-16k.wav")
    ap.add_argument("--code", default="000000",
                    help="pairing code (must match the server's)")
    ap.add_argument("--realtime", action="store_true",
                    help="pace chunks at 20 ms wall-clock (live-mic mode)")
    args = ap.parse_args()

    with wave.open(args.wav, "rb") as w:
        if (w.getnchannels() != 1 or w.getframerate() != SAMPLE_RATE
                or w.getsampwidth() != 2):
            sys.exit(f"ERROR: {args.wav} must be mono PCM16 16 kHz "
                     f"(got {w.getnchannels()}ch {w.getframerate()} Hz "
                     f"{w.getsampwidth() * 8}-bit)")
        pcm = w.readframes(w.getnframes())
    total_frames = len(pcm) // 2
    print(f"source: {args.wav} — {total_frames} samples, "
          f"{total_frames / SAMPLE_RATE:.3f} s", flush=True)

    async with websockets.connect(args.url, max_size=None) as ws:
        await ws.send(json.dumps({
            "type": "hello", "pairing_code": args.code,
            "sample_rate": SAMPLE_RATE, "channels": 1, "format": "pcm16",
            "device": "test_client (simulated phone)"}))
        reply = json.loads(await ws.recv())
        if reply.get("type") != "ready":
            sys.exit(f"ERROR: server did not accept hello: {reply}")
        print(f"paired, session {reply.get('session_id')}", flush=True)

        sent_frames = 0
        t0 = time.monotonic()
        for off in range(0, len(pcm), CHUNK_BYTES):
            chunk = pcm[off:off + CHUNK_BYTES]
            await ws.send(chunk)
            sent_frames += len(chunk) // 2
            if args.realtime:
                # pace: next chunk due 20 ms after the previous one
                due = t0 + (sent_frames / SAMPLE_RATE)
                delay = due - time.monotonic()
                if delay > 0:
                    await asyncio.sleep(delay)
        elapsed = time.monotonic() - t0
        print(f"sent {sent_frames} samples in {elapsed:.2f} s "
              f"({len(pcm)} bytes, {sent_frames // CHUNK_SAMPLES} chunks)",
              flush=True)

        await ws.send(json.dumps({"type": "stop"}))
        done = json.loads(await ws.recv())
        print(f"server: {done}", flush=True)

        if done.get("type") == "done" and done.get("frames") == sent_frames:
            print(f"STREAM OK — server received all {sent_frames} samples "
                  f"({done['duration_s']} s), no loss", flush=True)
            return 0
        print(f"STREAM MISMATCH — sent {sent_frames} samples, server got "
              f"{done.get('frames')}", flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
