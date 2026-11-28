#!/usr/bin/env python3
"""WebRTC PC peer — voice-typing keyboard, phone-as-mic (Track B).

What this is
------------
The production audio path from PHONE-MIC.md §4/§8: an ``aiortc``
``RTCPeerConnection`` on the PC. The phone's Opus audio track arrives
over DTLS-SRTP (via Cloudflare TURN, then coturn-on-VPS — both from
config, time-limited TURN REST credentials per §6), ``aiortc`` decodes
Opus to PCM, and this module resamples to **PCM16 16 kHz mono, 20 ms
frames** and appends each frame to the engine's audio queue — the same
format, and the same queue shape, as the local-mic path. The engine
cannot tell whether a frame came from the local mic or the phone.

Engine handoff — the contract (see also ``phone_mic_source.py``)
---------------------------------------------------------------
``PhoneMicReceiver.audio_queue`` is an ``asyncio.Queue[bytes]`` where
every item is exactly one 20 ms frame: 320 samples, 640 bytes, PCM16
little-endian mono @ 16 kHz. ``PhoneAudioSource`` wraps that queue with
``collect(seconds) -> bytes``, which returns a plain PCM16 byte string
ready for ``Engine.transcribe_bytes(pcm16_bytes, sample_rate=16000)``
— the exact method the engine already exposes (``engine/engine.py``).
Mic switching is a producer swap: the app feeds the engine from the
local mic's queue or from this queue; the engine is untouched.

Audio facts that matter (verified by ``test_webrtc_loopback.py``):
* aiortc decodes Opus to 48 kHz ``s16`` frames (20 ms = 960 samples).
  This module resamples 48 kHz -> 16 kHz with ``av.AudioResampler``.
  Resampling is NOT bit-identical to the source PCM (no resampler is),
  so the WebRTC path is verified by frame count + duration + waveform
  similarity, NOT by SHA-256. The SHA-256 byte-identical check belongs
  to the WebSocket relay regression test (``relay_server.py``), which
  carries raw PCM and proves the ingest contract.
* One 20 ms Opus packet in -> one 20 ms PCM16 frame out. No gaps are
  invented: if the network drops a packet, the queue simply has no
  frame for that slot (the engine sees a shorter utterance, never
  silence typed as speech).

Signaling: this module speaks the protocol in ``signaling_server.py``
(register -> wait peer_joined -> offer -> answer + ICE both ways).
The PC is the offerer (it already holds the session when the phone
joins, and the PC app shows the QR code first). The ``register``
message carries the PC's own ``ice_servers`` (Cloudflare TURN creds,
fresh per session) so the server can forward them to the phone in
``joined`` and append its coturn fallback — the phone's whole TURN
list arrives in that one reply (PHONE-MIC.md §14).

Failure handling (PHONE-MIC.md §8): if the peer connection drops, the
app shows "Phone disconnected — tap to reconnect" and falls back to
the local mic; it never types silence or garbage. Reconnect = re-pair
(one QR scan) or, while the session is still live, ICE restart via
``restart_ice()``.

Dependencies: aiortc + av + websockets. On this VM they live in the
dedicated venv ``phone/.venv-webrtc`` (aiortc 1.17.0, av 19.0.2) —
deliberately SEPARATE from the engine venvs, because av 19.0.2 breaks
faster-whisper 1.2.1 (see ARCHITECTURE.md §3; the engine pins av
16.1.0). Never install aiortc into ``~/whisper-venv``.

Usage:
    from webrtc_pc import PhoneMicReceiver, PhoneAudioSource
    rx = PhoneMicReceiver(ice_servers=[...])
    await rx.connect("wss://signal.example.com", session_id, "123456")
    src = PhoneAudioSource(rx.audio_queue)
    pcm = await src.collect(seconds=5)          # bytes for the engine
    text = engine.transcribe_bytes(pcm, sample_rate=16000)
"""

from __future__ import annotations

import asyncio
import json
import logging
import time

try:
    import websockets
except ImportError:  # pragma: no cover
    raise SystemExit("websockets is not installed. Run: pip install websockets")

try:
    from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection
    from av import AudioFrame, AudioResampler
except ImportError as exc:  # pragma: no cover
    raise SystemExit(
        "aiortc/av not installed. On this VM use phone/.venv-webrtc "
        f"(aiortc 1.17.0 + av 19.0.2). Original error: {exc}")

__all__ = ["PhoneMicReceiver", "PhoneAudioSource", "build_ice_servers",
           "ice_servers_to_json", "SAMPLE_RATE", "FRAME_SAMPLES",
           "FRAME_BYTES"]

SAMPLE_RATE = 16000        # engine contract: PCM16 16 kHz mono
FRAME_SAMPLES = 320        # 20 ms @ 16 kHz
FRAME_BYTES = FRAME_SAMPLES * 2
_OPUS_RATE = 48000         # what aiortc's Opus decoder outputs

log = logging.getLogger("webrtc_pc")


def build_ice_servers(entries: list[dict]) -> list[RTCIceServer]:
    """Build aiortc iceServers from config entries.

    Each entry: {"urls": "turn:...", "username": "...",
    "credential": "..."} — exactly what ``turn_credentials.mint`` +
    ``to_ice_server`` produce. Entries are tried in order, so list
    Cloudflare TURN first, coturn-on-VPS second (PHONE-MIC.md §3).

    ``urls`` may be one string or a list of strings (the Android
    contract allows both, and so does aiortc's ``RTCIceServer`` —
    verified: a list passes through unchanged, a string stays a
    string). A legacy singular ``"url"`` key is accepted too.
    Malformed entries (no usable URL) are skipped with a warning
    instead of crashing the receiver — one bad line in config must
    never kill the whole mic.
    """
    servers = []
    for e in entries or []:
        if not isinstance(e, dict):
            log.warning("skipping non-dict ice server entry: %r", type(e))
            continue
        urls = e.get("urls", e.get("url"))
        # Preserve the sender's shape: a string stays a string, a list
        # stays a list (aiortc accepts both, Android accepts both).
        if isinstance(urls, str):
            if not urls:
                log.warning("skipping ice server entry with no usable urls: "
                            "keys=%s", sorted(e.keys()))
                continue
            kept_urls = urls
        elif isinstance(urls, list):
            kept = [u for u in urls if isinstance(u, str) and u]
            if not kept:
                log.warning("skipping ice server entry with no usable urls: "
                            "keys=%s", sorted(e.keys()))
                continue
            kept_urls = kept
        else:
            log.warning("skipping ice server entry with no usable urls: "
                        "keys=%s", sorted(e.keys()))
            continue
        servers.append(RTCIceServer(
            urls=kept_urls,
            username=e.get("username"),
            credential=e.get("credential"),
            credentialType=e.get("credentialType", "password")))
    return servers


def ice_servers_to_json(servers: list[RTCIceServer]) -> list[dict]:
    """Serialize aiortc iceServers back to plain JSON entries.

    Used by :meth:`PhoneMicReceiver.connect`: the PC sends its own
    TURN entries (Cloudflare creds, fetched fresh per session) in its
    ``register`` message so the signaling server can forward them to
    the phone in ``joined`` (signaling_server.py). ``urls`` keeps
    whatever shape it had (string or list). Credentials travel only
    over the wss:// signaling socket, are short-lived (~1 h), and are
    never logged here.
    """
    out = []
    for s in servers or []:
        entry: dict = {"urls": s.urls}
        if s.username:
            entry["username"] = s.username
        if s.credential:
            entry["credential"] = s.credential
        if getattr(s, "credentialType", "password") != "password":
            entry["credentialType"] = s.credentialType
        out.append(entry)
    return out


class PhoneAudioSource:
    """Engine-side view of the phone mic: a queue of 20 ms PCM16 frames.

    This is the handoff. The local-mic path (Milestone 1) produces the
    same object shape — a stream of 640-byte frames — so the engine
    input code is identical for both sources; only the producer differs.
    """

    def __init__(self, queue: asyncio.Queue):
        self.queue = queue
        self.frames_received = 0
        self.samples_received = 0

    async def collect(self, seconds: float) -> bytes:
        """Collect ~``seconds`` of audio -> one PCM16 byte string.

        Blocks until that many frames arrive (or the queue closes).
        Returns fewer bytes only if the stream ends early — the caller
        must check ``len(pcm)`` before transcribing.
        """
        want_frames = max(1, int(round(seconds * SAMPLE_RATE / FRAME_SAMPLES)))
        out = bytearray()
        for _ in range(want_frames):
            frame = await self.queue.get()
            if frame is None:  # end-of-stream sentinel
                break
            out += frame
        return bytes(out)

    def read_available(self) -> bytes:
        """Non-blocking drain: whatever frames are queued right now."""
        out = bytearray()
        while not self.queue.empty():
            frame = self.queue.get_nowait()
            if frame is None:
                break
            out += frame
        return bytes(out)


class PhoneMicReceiver:
    """aiortc PC peer: signaling + Opus decode -> PCM16 16 kHz queue."""

    def __init__(self, ice_servers: list[RTCIceServer] | None = None,
                 audio_queue: asyncio.Queue | None = None):
        self.ice_servers = ice_servers or []
        self.audio_queue: asyncio.Queue = audio_queue or asyncio.Queue()
        self.source = PhoneAudioSource(self.audio_queue)
        self.pc: RTCPeerConnection | None = None
        self._ws = None
        self._track_task: asyncio.Task | None = None
        self._resampler = AudioResampler(format="s16", layout="mono",
                                         rate=SAMPLE_RATE)
        self.frames_received = 0
        self.samples_received = 0
        self._remainder = b""   # sub-frame bytes carried to the next frame
        self.connected_at: float | None = None
        self._stopped = False

    # -- signaling + peer connection -------------------------------------

    async def connect(self, signaling_url: str, session_id: str,
                      pairing_code: str,
                      wait_peer_timeout_s: float = 600) -> None:
        """Register with signaling, wait for the phone, establish WebRTC.

        Raises on wrong/expired session (signaling close codes 4401–4405),
        on timeout waiting for the phone, or on ICE failure.
        """
        self._ws = await websockets.connect(signaling_url, max_size=64 * 1024)
        register: dict = {"type": "register", "session_id": session_id,
                          "pairing_code": pairing_code}
        # The phone gets its TURN servers from the server's "joined"
        # reply — so the PC sends its own entries (Cloudflare creds,
        # fetched fresh per session) here. The server forwards them
        # verbatim and appends its own coturn fallback. Without this
        # the phone builds a host/srflx-only PeerConnection and mobile
        # data behind carrier-grade NAT fails (PHONE-MIC.md §14).
        pc_ice = ice_servers_to_json(self.ice_servers)
        if pc_ice:
            register["ice_servers"] = pc_ice
        await self._ws.send(json.dumps(register))
        reply = json.loads(await self._ws.recv())
        if reply.get("type") != "registered":
            await self._ws.close()
            raise RuntimeError(f"signaling refused register: {reply}")
        log.info("registered session %s (expires in %ss)",
                 session_id, reply.get("expires_in_s"))

        config = RTCConfiguration(iceServers=self.ice_servers)
        self.pc = RTCPeerConnection(configuration=config)
        self.pc.on("track", self._on_track)
        self.pc.on("connectionstatechange", self._on_connection_state)
        self.pc.on("icecandidate", self._on_ice_candidate)

        # Wait for the phone to join, forwarding any early ICE/SDP.
        await self._wait_for_peer(wait_peer_timeout_s)

        # Create the offer (audio recvonly — the PC never sends audio).
        self.pc.addTransceiver("audio", direction="recvonly")
        offer = await self.pc.createOffer()
        await self.pc.setLocalDescription(offer)
        await self._ws.send(json.dumps({
            "type": "sdp", "sdp": {"type": offer.type, "sdp": offer.sdp}}))
        log.info("offer sent, waiting for answer")

        # Answer + remote ICE arrive on the signaling socket.
        await self._signaling_loop()

    async def _wait_for_peer(self, timeout_s: float):
        deadline = time.monotonic() + timeout_s
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("phone did not join before the timeout")
            raw = await asyncio.wait_for(self._ws.recv(), timeout=remaining)
            msg = json.loads(raw)
            if msg.get("type") == "peer_joined":
                log.info("phone joined session %s", msg.get("session_id"))
                return
            log.debug("ignoring pre-pair message %r", msg.get("type"))

    async def _signaling_loop(self):
        try:
            async for raw in self._ws:
                msg = json.loads(raw)
                mtype = msg.get("type")
                if mtype == "sdp" and self.pc is not None:
                    sdp = msg["sdp"]
                    from aiortc import RTCSessionDescription
                    await self.pc.setRemoteDescription(
                        RTCSessionDescription(sdp=sdp["sdp"], type=sdp["type"]))
                    log.info("answer applied")
                elif mtype == "ice" and self.pc is not None:
                    from aiortc import RTCIceCandidate
                    c = msg["candidate"]
                    await self.pc.addIceCandidate(RTCIceCandidate(
                        sdpMid=c.get("sdpMid"), sdpMLineIndex=c.get("sdpMLineIndex"),
                        candidate=c.get("candidate")))
                elif mtype == "peer_left":
                    log.warning("phone left the session")
                    await self.close()
                    return
                # Anything else: ignored, never forwarded anywhere.
        except websockets.ConnectionClosed:
            log.warning("signaling socket closed")
            await self.close()

    async def _on_ice_candidate(self, candidate):
        if candidate is None or self._ws is None:
            return
        await self._ws.send(json.dumps({"type": "ice", "candidate": {
            "candidate": candidate.to_sdp(),
            "sdpMid": candidate.sdpMid,
            "sdpMLineIndex": candidate.sdpMLineIndex}}))

    def _on_connection_state(self):
        state = self.pc.connectionState if self.pc else "closed"
        log.info("peer connection state: %s", state)
        if state == "connected":
            self.connected_at = time.monotonic()
        elif state in ("failed", "closed", "disconnected"):
            # Never type silence: signal end-of-stream to the queue.
            self.audio_queue.put_nowait(None)

    # -- audio: Opus track -> PCM16 16 kHz frames -------------------------

    def _on_track(self, track):
        log.info("track received: kind=%s id=%s", track.kind, track.id)
        if track.kind != "audio":
            return
        self._track_task = asyncio.create_task(self._consume_track(track))

    async def _consume_track(self, track):
        """recv() decoded 48 kHz frames, resample to 16 kHz, queue them."""
        try:
            while not self._stopped:
                frame = await track.recv()  # av.AudioFrame, s16, 48 kHz
                self._queue_pcm(self._resample_frame(frame))
        except Exception as exc:  # track ended / peer gone
            log.info("audio track ended: %s", exc)
        finally:
            self.audio_queue.put_nowait(None)

    def _queue_pcm(self, pcm16: bytes) -> None:
        """Append PCM16 16 kHz bytes to the engine queue as 20 ms frames.

        Split into exact 20 ms frames (resampler output is 320-sample
        aligned in practice; never emit a short frame to the engine —
        carry the remainder over).
        """
        if not pcm16:
            return
        self._remainder += pcm16
        buf = self._remainder
        n_full = len(buf) // FRAME_BYTES * FRAME_BYTES
        for off in range(0, n_full, FRAME_BYTES):
            chunk = buf[off:off + FRAME_BYTES]
            self.audio_queue.put_nowait(chunk)
            self.frames_received += 1
            self.samples_received += FRAME_SAMPLES
        self._remainder = buf[n_full:]

    def _resample_frame(self, frame: AudioFrame) -> bytes:
        """One 48 kHz s16 AudioFrame -> PCM16 16 kHz mono bytes."""
        out_frames = self._resampler.resample(frame)
        return b"".join(f.to_ndarray().tobytes() for f in out_frames)

    # -- teardown / reconnect ---------------------------------------------

    async def restart_ice(self):
        """ICE restart while the session is still live (PHONE-MIC.md §8)."""
        if self.pc is None:
            raise RuntimeError("no peer connection to restart")
        await self.pc.restartIce()

    async def close(self):
        self._stopped = True
        if self._track_task is not None:
            self._track_task.cancel()
        if self.pc is not None:
            await self.pc.close()
            self.pc = None
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
        self.audio_queue.put_nowait(None)


# -- standalone smoke: register + wait (no audio without a phone) --------
#   python webrtc_pc.py --signaling ws://127.0.0.1:8766 \
#       --session <uuid> --code 123456
if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(description="Phone-mic WebRTC receiver (PC)")
    ap.add_argument("--signaling", default="ws://127.0.0.1:8766")
    ap.add_argument("--session", default=str(__import__("uuid").uuid4()))
    ap.add_argument("--code", required=True, help="6-digit pairing code")
    ap.add_argument("--turn", action="append", default=[],
                    help="TURN url (repeatable); credentials via TURN_USER/TURN_PASS env")
    args = ap.parse_args()

    ice = [RTCIceServer(urls=u, username=__import__("os").environ.get("TURN_USER"),
                        credential=__import__("os").environ.get("TURN_PASS"))
           for u in args.turn]

    async def _run():
        rx = PhoneMicReceiver(ice_servers=ice)
        print(f"session {args.session} code {args.code} — "
              f"show the QR, wait for the phone…", flush=True)
        await rx.connect(args.signaling, args.session, args.code)
        print("WebRTC connected — audio frames arriving on rx.audio_queue",
              flush=True)
        await asyncio.Future()

    try:
        asyncio.run(_run())
    except KeyboardInterrupt:
        print("\nstopped", flush=True)
