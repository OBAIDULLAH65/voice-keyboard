"""Cross-check: does OmiKhan Whisper-medium output English script for
English audio under the transformers path (fp32, language=english),
or is the Bengali-script output a property of the fine-tuned model
rather than the faster-whisper/CT2 path?

Same decoding as eval_whisper.py, but language=english on the
5.3 s English sample.
"""
import time

import soundfile as sf
import torch
from transformers import WhisperForConditionalGeneration, WhisperProcessor

MODEL = "/home/hatch/workspace/goals/goal/hidden_files/data/cv-bn/ready-models/omikhan-medium"
WAV = "/home/hatch/workspace/goals/goal/app/engine/english-sample-16k.wav"
REF = ("The meeting is at nine tomorrow morning, please do not be late. "
       "The shop has forty nine products on sale this week.")

t0 = time.time()
processor = WhisperProcessor.from_pretrained(MODEL)
model = WhisperForConditionalGeneration.from_pretrained(
    MODEL, dtype=torch.float32)
model.config.forced_decoder_ids = None
model.generation_config.language = "english"
model.generation_config.task = "transcribe"
model.eval()
print(f"load: {time.time() - t0:.1f}s", flush=True)

audio, sr = sf.read(WAV)
feats = processor.feature_extractor(
    audio, sampling_rate=16000, return_tensors="pt").input_features
t0 = time.time()
with torch.no_grad():
    ids = model.generate(feats, max_new_tokens=225)
hyp = processor.tokenizer.batch_decode(ids, skip_special_tokens=True)[0].strip()
print(f"transcribe: {time.time() - t0:.1f}s", flush=True)
print(f"HYP: {hyp}", flush=True)
print(f"REF: {REF}", flush=True)
