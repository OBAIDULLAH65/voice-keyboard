#!/usr/bin/env python3
"""WebRTC audio-path test — voice-typing keyboard, phone-as-mic (Track B).

Two modes:

DEFAULT (codec path, runs on this VM):
  Reads the 16 kHz test wav, resamples to 48 kHz, encodes to Opus with
  ``av`` (libopus — the same encoder/decoder aiortc uses internally),
  decodes back to 48 kHz ``AudioFrame``s — exactly what aiortc's
  ``track.recv()`` yields — and feeds each frame through the REAL
  production code in ``webrtc_pc.PhoneMicReceiver``:
  ``_resample_frame()`` (48 kHz -> 16 kHz) + ``_queue_pcm()`` (exact
  20 ms frames onto the engine queue). Asserts frame count, duration,
  waveform similarity and the 640-byte queue shape.

--live (full peer connection, needs a network where UDP works):
  Two ``aiortc`` peers in one process (sender = simulated phone,
  receiver = ``PhoneMicReceiver``) exchanging SDP/ICE directly.
  This CANNOT run on this VM: the sandbox blocks UDP outright
  (aioice logs ``error_received([Errno 1] Operation not permitted)``,
  ICE never leaves "gathering", no peer connection ever forms — proven
  2026-11-28). It is kept here for a real machine (Mim's PC / the VPS),
  where the same code runs unchanged. A --live failure on this VM is an
  environment fact, not a code failure — the test says so plainly.

What is asserted (codec path — and why THESE checks, not SHA-256):
* Frame count: received samples within 1 frame (320 samples) of the
  source — no dropped/duplicated 20 ms slots.
* Duration: received seconds within 0.1 s of the source excerpt.
* Waveform similarity: Pearson correlation >= 0.98 and mean absolute
  difference <= 10% of the signal RMS, measured at the best alignment
  lag (the Opus codec adds a fixed ~6.5 ms delay, so the comparison
  allows a constant shift — see compare_aligned()). The absolute LSB
  figure is NOT thresholded on its own: Opus at 24 kbps is lossy, and
  on this clip (RMS ~4592 LSB) its quantisation noise is ~244 LSB
  mean abs — 5% of RMS. A broken path (wrong channel, garbage)
  measures ~1500 LSB / 33% of RMS, so the 10% bound separates
  "codec working" from "path broken" with wide margin. The path is
  16 kHz -> Opus -> 48 kHz -> 16 kHz; TWO resamples + a lossy codec,
  so bit-identical output is impossible by construction. The
  byte-identical SHA-256 check belongs to the WebSocket relay test
  (``relay_server.py``), which carries raw PCM.
* Queue shape: every queued item is exactly 640 bytes (20 ms @ 16 kHz).

Usage:
  python test_webrtc_loopback.py [--wav <16k mono wav>] [--seconds 5]
  python test_webrtc_loopback.py --live [--seconds 5]
Run with phone/.venv-webrtc (aiortc 1.17.0). To test the av-16.1.0
question (WEBRTC-MIGRATION.md), run the same script with a venv that
pins av==16.1.0 — the script prints the av version it ran under.
"""

from __future__ import annotations

import argparse
import asyncio
from fractions import Fraction
import sys
import wave

import numpy as np

sys.path.insert(0, __file__.rsplit("/", 1)[0])

import av  # noqa: E402
from aiortc import MediaStreamTrack, RTCPeerConnection  # noqa: E402
from aiortc.mediastreams import MediaStreamError  # noqa: E402

from webrtc_pc import FRAME_BYTES, PhoneMicReceiver  # noqa: E402

SAMPLE_RATE = 16000
OPUS_RATE = 48000
FRAME_48K = 960  # 20 ms @ 48 kHz


def read_wav_excerpt(path: str, seconds: float) -> np.ndarray:
    """Mono PCM16 16 kHz -> int16 numpy array, first ``seconds``."""
    with wave.open(path, "rb") as w:
        assert w.getnchannels() == 1 and w.getframerate() == 16000 \
            and w.getsampwidth() == 2, "need mono PCM16 16 kHz wav"
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    return pcm[: int(seconds * SAMPLE_RATE)]


def resample_16k_to_48k(pcm16: np.ndarray) -> np.ndarray:
    """16 kHz int16 -> 48 kHz int16 (av resampler, whole clip)."""
    frame = av.AudioFrame(format="s16", layout="mono", samples=len(pcm16))
    frame.sample_rate = SAMPLE_RATE
    frame.planes[0].update(pcm16.tobytes())
    resampler = av.AudioResampler(format="s16", layout="mono", rate=OPUS_RATE)
    out = b"".join(f.to_ndarray().tobytes()
                   for f in resampler.resample(frame))
    return np.frombuffer(out, dtype=np.int16)


def opus_roundtrip(pcm48: np.ndarray) -> list[av.AudioFrame]:
    """48 kHz PCM -> Opus packets -> decoded 48 kHz AudioFrames.

    Same libopus encoder/decoder aiortc uses; 20 ms frames, 24 kbps
    (the v1 default, PHONE-MIC.md §4). Returns the decoded frames in
    order — the exact objects ``track.recv()`` would yield.
    """
    encoder = av.CodecContext.create("libopus", "w")
    encoder.sample_rate = OPUS_RATE
    encoder.format = "s16"
    encoder.layout = "mono"
    encoder.bit_rate = 24000
    encoder.time_base = Fraction(1, 48000)
    decoder = av.CodecContext.create("opus", "r")
    decoded: list[av.AudioFrame] = []
    n = len(pcm48) // FRAME_48K * FRAME_48K
    for off in range(0, n, FRAME_48K):
        frame = av.AudioFrame(format="s16", layout="mono", samples=FRAME_48K)
        frame.sample_rate = OPUS_RATE
        frame.pts = off
        frame.time_base = Fraction(1, 48000)
        frame.planes[0].update(pcm48[off:off + FRAME_48K].tobytes())
        for packet in encoder.encode(frame):
            decoded.extend(decoder.decode(packet))
    for packet in encoder.encode(None):  # flush
        decoded.extend(decoder.decode(packet))
    decoded.extend(decoder.decode(None))
    return [f for f in decoded if f.samples > 0]


def _corr_at(src: np.ndarray, got: np.ndarray, lag: int) -> float:
    """Pearson correlation of src vs got shifted by ``lag`` samples."""
    if lag >= 0:
        a, b = src[:len(src) - lag], got[lag:lag + len(src) - lag]
    else:
        a, b = src[-lag:], got[:len(src) + lag]
    n = min(len(a), len(b))
    if n < 1000:
        return -1.0
    return float(np.corrcoef(a[:n].astype(np.float64),
                             b[:n].astype(np.float64))[0, 1])


def compare_aligned(src: np.ndarray, got: np.ndarray,
                    max_lag: int = 2000) -> dict:
    """Compare two PCM16 arrays allowing a fixed time shift.

    The Opus codec has a fixed algorithmic delay (~6.5 ms: encoder
    lookahead + decoder priming — 312 samples at 48 kHz, 104 at
    16 kHz), so the received waveform is the source shifted by a
    constant lag. The engine transcribes utterances, so absolute
    alignment is irrelevant — but a sample-wise comparison MUST account
    for the shift, or it measures the delay instead of the audio.
    Correlation is extremely lag-sensitive (lag 100 -> 0.70, lag 104
    -> 0.99 on the test clip), so the search is two-stage: coarse
    (step 10) then exact (step 1 around the coarse peak).
    """
    best_lag, best_corr = 0, -1.0
    for lag in range(-max_lag, max_lag + 1, 10):
        c = _corr_at(src, got, lag)
        if c > best_corr:
            best_lag, best_corr = lag, c
    for lag in range(best_lag - 12, best_lag + 13):
        c = _corr_at(src, got, lag)
        if c > best_corr:
            best_lag, best_corr = lag, c
    if best_lag >= 0:
        a, b = src[:len(src) - best_lag], got[best_lag:best_lag + len(src) - best_lag]
    else:
        a, b = src[-best_lag:], got[:len(src) + best_lag]
    n = min(len(a), len(b))
    mean_abs = float(np.mean(np.abs(a[:n].astype(np.float64)
                                    - b[:n].astype(np.float64)))) if n else float("inf")
    return {"lag": best_lag, "correlation": best_corr,
            "mean_abs_diff_lsb": mean_abs}


def run_codec_path(wav_path: str, seconds: float) -> dict:
    """Opus round-trip through the REAL receiver methods. No network."""
    src = read_wav_excerpt(wav_path, seconds)
    pcm48 = resample_16k_to_48k(src)
    decoded = opus_roundtrip(pcm48)
    rx = PhoneMicReceiver(ice_servers=[])
    bad_shapes = 0
    for frame in decoded:
        rx._queue_pcm(rx._resample_frame(frame))
    received = bytearray()
    while not rx.audio_queue.empty():
        chunk = rx.audio_queue.get_nowait()
        if chunk is None:
            break
        if len(chunk) != FRAME_BYTES:
            bad_shapes += 1
        received += chunk
    got = np.frombuffer(bytes(received), dtype=np.int16)
    cmp_ = compare_aligned(src, got)
    rms = float(np.sqrt((src.astype(np.float64) ** 2).mean()))
    return {
        "mode": "codec",
        "av_version": av.__version__,
        "opus_frames": len(decoded),
        "source_samples": len(src),
        "received_samples": len(got),
        "sample_delta": len(got) - len(src),
        "received_seconds": len(got) / SAMPLE_RATE,
        "source_seconds": len(src) / SAMPLE_RATE,
        "lag_samples": cmp_["lag"],
        "correlation": cmp_["correlation"],
        "mean_abs_diff_lsb": cmp_["mean_abs_diff_lsb"],
        "mean_abs_diff_rms_ratio": cmp_["mean_abs_diff_lsb"] / rms,
        "bad_shapes": bad_shapes,
        "frames_received": rx.frames_received,
    }


class WavAudioTrack(MediaStreamTrack):
    """Simulated phone: 20 ms Opus frames from pre-resampled PCM."""

    kind = "audio"

    def __init__(self, frames48: list[np.ndarray]):
        super().__init__()
        self._frames = frames48
        self._idx = 0

    async def recv(self):
        if self._idx >= len(self._frames):
            raise MediaStreamError
        pts, time_base = await self.next_timestamp()
        frame = av.AudioFrame(format="s16", layout="mono",
                              samples=FRAME_48K)
        frame.sample_rate = OPUS_RATE
        frame.pts = pts
        frame.time_base = time_base
        frame.planes[0].update(self._frames[self._idx].tobytes())
        self._idx += 1
        return frame


async def run_live_loopback(wav_path: str, seconds: float) -> dict:
    """Two aiortc peers in-process. REQUIRES working UDP (not this VM)."""
    src = read_wav_excerpt(wav_path, seconds)
    pcm48 = resample_16k_to_48k(src)
    n = len(pcm48) // FRAME_48K * FRAME_48K
    frames48 = [pcm48[i:i + FRAME_48K] for i in range(0, n, FRAME_48K)]

    rx = PhoneMicReceiver(ice_servers=[])
    sender = RTCPeerConnection()
    receiver_pc = RTCPeerConnection()
    receiver_pc.on("track", rx._on_track)

    @sender.on("icecandidate")
    async def _a(candidate):
        if candidate is not None:
            await receiver_pc.addIceCandidate(candidate)

    @receiver_pc.on("icecandidate")
    async def _b(candidate):
        if candidate is not None:
            await sender.addIceCandidate(candidate)

    sender.addTrack(WavAudioTrack(frames48))
    offer = await sender.createOffer()
    await sender.setLocalDescription(offer)
    await receiver_pc.setRemoteDescription(offer)
    answer = await receiver_pc.createAnswer()
    await receiver_pc.setLocalDescription(answer)
    await sender.setRemoteDescription(answer)

    received = bytearray()
    bad_shapes = 0
    deadline = asyncio.get_event_loop().time() + seconds + 10
    want_bytes = len(src) * 2
    connected = False
    while len(received) < want_bytes - FRAME_BYTES:
        remaining = deadline - asyncio.get_event_loop().time()
        if remaining <= 0:
            break
        if receiver_pc.connectionState == "connected":
            connected = True
        try:
            chunk = await asyncio.wait_for(rx.audio_queue.get(),
                                           timeout=remaining)
        except asyncio.TimeoutError:
            break
        if chunk is None:
            break
        if len(chunk) != FRAME_BYTES:
            bad_shapes += 1
        received += chunk

    await sender.close()
    await receiver_pc.close()
    await rx.close()

    got = np.frombuffer(bytes(received), dtype=np.int16)
    cmp_ = compare_aligned(src, got)
    rms = float(np.sqrt((src.astype(np.float64) ** 2).mean()))
    return {
        "mode": "live",
        "av_version": av.__version__,
        "peer_connected": connected,
        "source_samples": len(src),
        "received_samples": len(got),
        "sample_delta": len(got) - len(src),
        "received_seconds": len(got) / SAMPLE_RATE,
        "source_seconds": len(src) / SAMPLE_RATE,
        "lag_samples": cmp_["lag"],
        "correlation": cmp_["correlation"],
        "mean_abs_diff_lsb": cmp_["mean_abs_diff_lsb"],
        "mean_abs_diff_rms_ratio": cmp_["mean_abs_diff_lsb"] / rms,
        "bad_shapes": bad_shapes,
        "frames_received": rx.frames_received,
    }


def report(res: dict) -> bool:
    print(f"[{res['mode']}] av {res['av_version']}: source "
          f"{res['source_samples']} samples ({res['source_seconds']:.2f} s) "
          f"-> received {res['received_samples']} samples "
          f"({res['received_seconds']:.2f} s), "
          f"delta {res['sample_delta']} samples", flush=True)
    print(f"[{res['mode']}] correlation {res['correlation']:.4f} "
          f"(at lag {res['lag_samples']} samples = "
          f"{res['lag_samples'] / SAMPLE_RATE * 1000:.1f} ms), "
          f"mean abs diff {res['mean_abs_diff_lsb']:.2f} LSB "
          f"({res['mean_abs_diff_rms_ratio']:.3f} of signal RMS), "
          f"frames {res['frames_received']}, "
          f"bad shapes {res['bad_shapes']}", flush=True)
    checks = [
        ("frame count within 1 frame",
         abs(res["sample_delta"]) <= 320,
         f"delta {res['sample_delta']} samples"),
        ("duration within 0.1 s",
         abs(res["received_seconds"] - res["source_seconds"]) <= 0.1,
         f"{res['received_seconds']:.2f}s vs {res['source_seconds']:.2f}s"),
        ("correlation >= 0.98", res["correlation"] >= 0.98,
         f"{res['correlation']:.4f}"),
        ("mean abs diff <= 10% of RMS (codec quantisation noise)",
         res["mean_abs_diff_rms_ratio"] <= 0.10,
         f"{res['mean_abs_diff_lsb']:.2f} LSB = "
         f"{res['mean_abs_diff_rms_ratio']:.3f} of RMS"),
        ("all frames exactly 640 bytes", res["bad_shapes"] == 0,
         f"{res['bad_shapes']} bad"),
    ]
    if res["mode"] == "live":
        checks.insert(0, ("peer connection reached 'connected'",
                          res["peer_connected"], "ICE/DTLS"))
    ok = True
    for name, cond, detail in checks:
        print(f"{'PASS' if cond else 'FAIL'}  {name}  {detail}", flush=True)
        ok = ok and cond
    return ok


def main() -> int:
    ap = argparse.ArgumentParser(description="WebRTC audio-path test")
    ap.add_argument("--wav", default="../../hidden_files/test-audio-16k.wav")
    ap.add_argument("--seconds", type=float, default=5)
    ap.add_argument("--live", action="store_true",
                    help="full two-peer loopback (needs working UDP)")
    args = ap.parse_args()

    if args.live:
        res = asyncio.run(run_live_loopback(args.wav, args.seconds))
        if not res["peer_connected"]:
            print("NOTE: peer never connected — on this VM that is the "
                  "sandbox blocking UDP (aioice EPERM), not a code "
                  "failure. Run --live on a real machine.", flush=True)
    else:
        res = run_codec_path(args.wav, args.seconds)
    return 0 if report(res) else 1


if __name__ == "__main__":
    raise SystemExit(main())
