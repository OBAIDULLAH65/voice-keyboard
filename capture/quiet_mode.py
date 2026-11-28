"""Whisper / quiet mode (feature #3) — speak softly, still accurate.

INTEGRATION (for the coordinator — main.py / ui/config.py wiring, NOT done here)
--------------------------------------------------------------------------------
Config fields (ui/config.py):
  quiet_mode: bool        (default False — normal mode is the default)
  quiet_gain_db: float    (default 18.0; see QuietModeConfig.gain_db)
  quiet_vad_threshold_dbfs: float (default -50.0; lower than normal -40)
  quiet_noise_suppression: bool   (default False — off, see below)

main.py hook points:
  - In the capture path (Milestone 1), when config.quiet_mode is on,
    wrap each frame: ``frame = amplify_quiet_audio(frame,
    config.quiet_gain_db)`` before VAD + transcription, and build the
    VAD with threshold ``config.quiet_vad_threshold_dbfs``.
  - Settings UI: one "Quiet mode" toggle + gain slider (0–30 dB).

What this is (FEATURE-RESEARCH §3): mic-gain staging + a VAD threshold
tuned for soft speech. Whisper-level speech sits ~-30 dBFS; +18 dB of
gain brings it back to normal dictation level (~-12 dBFS) before the
engine ever sees it.

Safety rules, enforced here and tested:
  * NEVER hard-clip: gain is followed by a smooth soft limiter, so the
    output peak is always < 0 dBFS no matter how loud the input gets.
    A loud cough in quiet mode must not become a square wave.
  * NO noise pumping: pure digital silence stays silence after gain
    (0 * gain = 0). Gain is linear — it cannot invent sound where
    there is none. (Real-room hiss is a different problem; that is
    what noise_suppression is for, and it is OFF by default because
    suppression can hurt WER — BUILD-ORDER.md Wave 1 #9.)
  * noise_suppression=True applies only a light noise GATE (frames
    below the VAD threshold are attenuated 20 dB, not deleted). Real
    RNNoise suppression is M1/Wave-1 #9 work and plugs in here later
    behind the same flag — it must never change this module's API.

STATUS: code-complete. Needs only the M1 live-mic seam to run live;
all verification below uses file-based audio doubles.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass

__all__ = ["QuietModeConfig", "amplify_quiet_audio", "measure_rms_dbfs",
           "apply_quiet_mode"]

# Full-scale reference for int16 PCM.
_FULL_SCALE = 32768.0


@dataclass
class QuietModeConfig:
    """Quiet-mode settings. Defaults are the researched values (§3)."""
    gain_db: float = 18.0
    # Lower than the normal VAD threshold (-40 dBFS): soft speech must
    # still count as speech, or the session segments it away.
    vad_threshold_dbfs: float = -50.0
    # Off by default: suppression can hurt WER (BUILD-ORDER Wave 1 #9).
    noise_suppression: bool = False


def measure_rms_dbfs(pcm_bytes: bytes) -> float:
    """RMS level in dBFS of PCM16 mono bytes; -inf for digital silence."""
    if not pcm_bytes:
        return float("-inf")
    n = len(pcm_bytes) // 2
    if n == 0:
        return float("-inf")
    samples = struct.unpack(f"<{n}h", pcm_bytes[:2 * n])
    mean_sq = sum(s * s for s in samples) / n
    if mean_sq <= 0:
        return float("-inf")
    return 20.0 * math.log10(math.sqrt(mean_sq) / _FULL_SCALE)


def _peak_dbfs(pcm_bytes: bytes) -> float:
    """Peak level in dBFS; -inf for digital silence."""
    if not pcm_bytes:
        return float("-inf")
    n = len(pcm_bytes) // 2
    samples = struct.unpack(f"<{n}h", pcm_bytes[:2 * n])
    peak = max((abs(s) for s in samples), default=0)
    if peak <= 0:
        return float("-inf")
    return 20.0 * math.log10(peak / _FULL_SCALE)


def amplify_quiet_audio(pcm_bytes: bytes, gain_db: float) -> bytes:
    """Apply ``gain_db`` of gain to PCM16 audio with soft-clip protection.

    Linear gain, then a smooth rational soft limiter on the normalised
    signal: ``y = x / (1 + |x|^10)^(1/10)`` with ``x`` the gained
    signal in [-inf, inf]. This limiter is near-identity for in-range
    audio (|x| <= 0.5 passes within ~2 LSB, so quiet speech is
    delivered faithfully) yet asymptotes to +/-1, so the output peak
    is always < 0 dBFS and loud inputs are compressed smoothly instead
    of hard-clipping. (A plain tanh limiter was rejected: it compresses
    even in-range signals and turns a loud sine into a square wave.)
    Digital silence (all zeros) passes through unchanged: no noise
    pumping, by construction.
    """
    if not pcm_bytes:
        return b""
    n = len(pcm_bytes) // 2
    samples = struct.unpack(f"<{n}h", pcm_bytes[:2 * n])
    gain = 10.0 ** (gain_db / 20.0)
    out = []
    for s in samples:
        x = (s / _FULL_SCALE) * gain
        # Rational soft limiter: |y| < 1 always, y ~= x for |x| << 1.
        ax = abs(x)
        y = x / ((1.0 + ax ** 10) ** 0.1)
        v = int(round(y * 32767.0))
        out.append(max(-32767, min(32767, v)))
    return struct.pack(f"<{n}h", *out)


def apply_quiet_mode(pcm_bytes: bytes,
                     config: QuietModeConfig | None = None) -> bytes:
    """One-call quiet-mode processing for a frame: gain (+ optional gate).

    With noise_suppression on, frames below the VAD threshold are
    attenuated a further 20 dB (a gate, not deletion — a soft word
    starting mid-frame must not be chopped). Default config = gain
    only, suppression off.
    """
    cfg = config or QuietModeConfig()
    out = amplify_quiet_audio(pcm_bytes, cfg.gain_db)
    if cfg.noise_suppression and measure_rms_dbfs(out) < cfg.vad_threshold_dbfs:
        # Gate: attenuate, don't zero — keeps frame timing intact.
        n = len(out) // 2
        samples = struct.unpack(f"<{n}h", out[:2 * n])
        gate = 10.0 ** (-20.0 / 20.0)
        out = struct.pack(f"<{n}h",
                          *(max(-32767, min(32767, int(round(s * gate))))
                            for s in samples))
    return out
