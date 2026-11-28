#!/usr/bin/env python3
"""Phone-mic -> engine adapter — voice-typing keyboard (Track B).

This is the wiring point between the phone audio channel and the
transcription engine. It is deliberately tiny: the engine already
exposes ``transcribe_bytes(pcm16_bytes, sample_rate=16000)``
(``engine/engine.py``), and the phone channel already produces 20 ms
PCM16 16 kHz frames (``webrtc_pc.PhoneAudioSource``). This module just
joins them, with the same "collect an utterance, then transcribe"
shape the local-mic path (Milestone 1) will use — so swapping the mic
source is a one-line producer change, never an engine change.

Wiring into the app (for the app track — NOT done here, on purpose)
-------------------------------------------------------------------
``main.py`` today has NO audio-capture seam: ``start_dictation`` /
``stop_dictation`` only flip tray state and log; live mic capture is
Milestone 1, not built yet. Editing ``main.py`` now to call this module
would be dead code wired to a button that does nothing. So this module
ships as the tested adapter + the exact call site, and the app track
wires it when Milestone 1 lands:

    # in main.py, inside start_dictation(), when config.phone_mic_enabled:
    from phone.phone_mic_source import start_phone_mic, transcribe_utterance
    source = await start_phone_mic(config)   # -> PhoneAudioSource
    ...
    # in stop_dictation():
    text = transcribe_utterance(engine, source, seconds=...)

    # then the existing on_transcript_ready(text, tray) path takes over
    # (review dialog -> convert -> type). Nothing downstream changes.

``config.phone_mic_enabled`` already exists in ``ui/config.py`` — the
setting is there, waiting for this source.

Dependencies: stdlib only (plus whatever the caller passes in:
an ``asyncio.Queue`` of frames and an engine with ``transcribe_bytes``).
"""

from __future__ import annotations

import asyncio
import json
import os
import uuid

__all__ = ["transcribe_utterance", "start_phone_mic", "load_phone_config",
           "new_session"]

SAMPLE_RATE = 16000


def new_session() -> tuple[str, str]:
    """One pairing session: (session_id, 6-digit pairing code)."""
    return str(uuid.uuid4()), f"{uuid.uuid4().int % 1_000_000:06d}"


def load_phone_config(path: str | None = None) -> dict:
    """Load phone-mic config (signaling URL + ICE servers).

    Default path: ``phone/config.json`` next to this file; falls back
    to ``config.example.json`` values with empty TURN credentials
    (WebRTC still works host/srflx on LAN; TURN needs real creds).
    """
    here = os.path.dirname(os.path.abspath(__file__))
    path = path or os.path.join(here, "config.json")
    if not os.path.isfile(path):
        path = os.path.join(here, "config.example.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


async def start_phone_mic(config: dict, session_id: str | None = None,
                          pairing_code: str | None = None):
    """Start the WebRTC receiver; returns (receiver, source, session, code).

    The caller shows the QR code encoding
    ``{"v":1,"s":<signaling_url>,"i":<session_id>,"c":<code>}``
    (PHONE-MIC.md §5) and the phone joins. Audio lands on
    ``source`` (a ``PhoneAudioSource``) as 20 ms PCM16 frames.
    """
    # Imported here so this module stays importable without aiortc.
    from webrtc_pc import PhoneMicReceiver, build_ice_servers

    if session_id is None or pairing_code is None:
        fresh_id, fresh_code = new_session()
        session_id = session_id or fresh_id
        pairing_code = pairing_code or fresh_code
    ice = build_ice_servers(config.get("ice_servers", []))
    rx = PhoneMicReceiver(ice_servers=ice)
    # connect() sends those ice_servers in its register message; the
    # signaling server forwards them to the phone in "joined" and
    # appends its own coturn fallback (PHONE-MIC.md §14). The phone's
    # TURN list therefore comes from config + server, never hardcoded.
    await rx.connect(config["signaling_url"], session_id, pairing_code)
    return rx, rx.source, session_id, pairing_code


async def transcribe_utterance(engine, source, seconds: float) -> str:
    """Collect ``seconds`` of phone audio and transcribe it.

    Args:
        engine: Any engine with ``transcribe_bytes(pcm16_bytes,
            sample_rate=16000) -> str`` (QwenEngine, Distil Engine,
            V5 fallback — all share the method).
        source: ``PhoneAudioSource`` from ``webrtc_pc`` (or any object
            with ``await collect(seconds) -> bytes``).
        seconds: How much audio to collect before transcribing.

    Returns the plain transcript ("" if no audio arrived — the caller
    must NOT type an empty transcript).
    """
    pcm = await source.collect(seconds)
    if not pcm:
        return ""
    return engine.transcribe_bytes(pcm, sample_rate=SAMPLE_RATE)


# -- minimal CLI smoke: collect N seconds from a live receiver and print
#    how many bytes arrived (needs a paired phone; no engine needed).
#    python phone_mic_source.py --seconds 5 --session ... --code 123456
if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Phone-mic -> engine adapter")
    ap.add_argument("--seconds", type=float, default=5)
    ap.add_argument("--session", default=None)
    ap.add_argument("--code", default=None)
    ap.add_argument("--config", default=None)
    args = ap.parse_args()

    async def _run():
        cfg = load_phone_config(args.config)
        rx, src, sess, code = await start_phone_mic(
            cfg, args.session, args.code)
        print(f"session {sess} code {code} — speak now", flush=True)
        pcm = await src.collect(args.seconds)
        print(f"collected {len(pcm)} bytes = {len(pcm) // 2} samples "
              f"({len(pcm) / 2 / SAMPLE_RATE:.2f} s)", flush=True)
        await rx.close()

    asyncio.run(_run())
