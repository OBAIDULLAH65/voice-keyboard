"""Synthesize a SECOND short English sample with Chatterbox TTS (cached
model) for the Distil-Whisper English verification. Different sentence
from the first sample so the engine is checked on two independent
utterances. Reference text is fixed here so WER can be measured.
CPU-only, no network. Writes a 24 kHz wav; caller resamples to 16 kHz.
"""
import sys

REF_TEXT = ("Please send the report before Friday, and call the supplier "
            "about the delivery. The new headphones cost forty five dollars.")
OUT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/english-sample2-24k.wav"

from chatterbox.tts import ChatterboxTTS

model = ChatterboxTTS.from_pretrained(device="cpu")
wav = model.generate(REF_TEXT)  # torch tensor, 24 kHz
print(f"generated {wav.shape} samples at 24000 Hz", flush=True)

import soundfile as sf

sf.write(OUT, wav.squeeze(0).numpy(), 24000)
print(f"wrote {OUT}", flush=True)
print(f"REF: {REF_TEXT}", flush=True)
