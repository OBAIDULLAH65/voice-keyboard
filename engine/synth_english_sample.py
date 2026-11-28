"""Synthesize a short English sample with Chatterbox TTS (cached model)
for the OmiKhan English verification. Reference text is fixed here so
the WER can be measured against it. CPU-only, no network.
"""
import sys

REF_TEXT = ("The meeting is at nine tomorrow morning, please do not be late. "
            "The shop has forty nine products on sale this week.")
OUT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/english-sample-24k.wav"

from chatterbox.tts import ChatterboxTTS

model = ChatterboxTTS.from_pretrained(device="cpu")
wav = model.generate(REF_TEXT)  # torch tensor, 24 kHz
print(f"generated {wav.shape} samples at 24000 Hz", flush=True)

import soundfile as sf

sf.write(OUT, wav.squeeze(0).numpy(), 24000)
print(f"wrote {OUT}", flush=True)
print(f"REF: {REF_TEXT}", flush=True)
