# capture/models — Silero VAD model file

## What is here

`silero_vad.onnx` — the Silero voice-activity-detection model, run
directly through **onnxruntime** (raw ONNX, NOT the `silero-vad`
package — that package pulls torch as a hard dependency and would
kill the faster-whisper build's no-torch size advantage; see
BUILD-ORDER.md Milestone 1 and `packaging/requirements-mic.txt`).

- Size: 2,243,022 bytes
- SHA-256: `a4a068cd6cf1ea8355b84327595838ca748ec29a25bc91fc82e6c299ccdc5808`
- Source: `onnx-community/silero-vad` on Hugging Face
  (`https://huggingface.co/onnx-community/silero-vad/resolve/main/onnx/model.onnx`,
  downloaded 2026-11-28). This is the ONNX-Community conversion of
  the Silero VAD model (snakers4/silero-vad, MIT licence).
- Interface (verified with onnxruntime 1.32.0 on this VM):
  inputs `input` float32 [batch, samples], `state` float32 [2, 1, 128],
  `sr` int64 scalar; outputs `output` [batch, 1] speech probability
  0..1, `stateN` [2, 1, 128] next state.
- Frame size: **512 samples at 16 kHz (32 ms)**. The app's audio seam
  uses 480-sample (30 ms) frames, so `capture.SileroVAD` buffers
  internally and runs the model on whole 512-sample windows.
- Verified 2026-11-28 on real audio: 29 s Bengali dictation —
  mean probability 0.618, 65% of frames above 0.5; pure digital
  silence — max probability 0.044. (See `capture/test_m1.py`.)

## Re-download

If the file is ever lost, fetch it again from the URL above and check
the SHA-256 matches. The app also accepts a model at
`~/.cache/voice-keyboard/silero_vad.onnx`, or any path set in config
`vad_model_path` — see `capture.SileroVAD.default_model_path()`.

## Licence note

Silero VAD is MIT-licensed; the ONNX conversion is distributed under
the same terms by onnx-community. The model file is a runtime asset,
not source code — it is cached here next to the other models, not
committed to any repo.
