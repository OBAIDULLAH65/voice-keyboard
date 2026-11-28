"""Meeting / call notes, recorded locally (feature #9) — no bot, no cloud.

INTEGRATION (for the coordinator — main.py / ui/config.py wiring, NOT done here)
--------------------------------------------------------------------------------
Config fields (ui/config.py):
  notes_dir: str   (default "~/VoiceKeyboard/notes" — dated .md files land here)
  notes_summary_sentences: int (default 5)

main.py hook points:
  - A tray/menu action "Record meeting notes" calls:
        notes = MeetingNotes(notes_dir=config.notes_dir)
        result = notes.run(source, transcribe_fn=engine.transcribe_file,
                           source_label="Supplier call")
    where ``source`` is a WindowsLoopbackAudioSource (loopback + mic
    mixed — Windows-only, see capture/__init__.py) or the mic source.
    The returned .md path is shown to the user; nothing is typed.
  - transcribe_fn is ``engine.transcribe_file`` (wav path -> str), the
    same engine the dictation path uses. No engine change needed.

What this is (FEATURE-RESEARCH §9): press a key, record both sides —
the PC's own audio (a call, a video, a voice note playing) plus the
microphone — transcribe with the same engine, write a short summary.
Privacy: it records only when he presses the key, only on his own PC,
and the wav + notes never leave the PC.

Summary method — EXTRACTIVE ONLY, no LLM: sentences are scored by
keyword frequency (content words, stopwords excluded) and the top N
are returned in original order. The tiny-LLM cleanup tier (feature
#7) may upgrade this later to abstractive summaries; it plugs in by
replacing ``summarize()`` — the .md format and the run() pipeline do
not change.

STATUS: code-complete against the AudioSource seam. The Windows
loopback capture itself is Windows-only code, import-guarded in
capture/__init__.py (WindowsLoopbackAudioSource), and is NOT testable
on this Linux VM — flagged honestly, not faked. All verification here
uses FileAudioSource + a stub transcribe callable.
"""

from __future__ import annotations

import re
import tempfile
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import SAMPLE_RATE, AudioSource, write_pcm_wav

__all__ = ["MeetingNotes", "NotesResult", "summarize", "split_sentences"]

TranscribeFn = Callable[[str], str]

# Small English + Bengali stopword set for the extractive scorer.
# Deliberately short: this is a frequency scorer, not a parser. Words
# NOT in this set count as content words.
STOPWORDS = frozenset("""
a an the and or but if then else when while of to in on at for with by from
as is are was were be been being have has had do does did will would can
could should may might i you he she it we they this that these those there
here what which who whom how why not no yes very just also only even still
ami tumi se amra apni eta ota ki je ar na ha khub ekta kore theke jonno
""".split())


def split_sentences(text: str) -> list[str]:
    """Split transcript text into sentences (., !, ? and Bengali dari |)."""
    parts = re.split(r"(?<=[.!?।])\s+", text.strip())
    return [p.strip() for p in parts if p.strip()]


def _content_words(sentence: str) -> list[str]:
    words = re.findall(r"[\w\u0980-\u09FF]+", sentence.lower())
    return [w for w in words if w not in STOPWORDS and len(w) > 1]


def summarize(transcript: str, max_sentences: int = 5) -> list[str]:
    """Extractive summary: top sentences by keyword frequency, NO LLM.

    Scores each sentence by the summed frequency (across the whole
    transcript) of its content words, then returns the top
    ``max_sentences`` in their original order. Sentences with no
    content words score 0 and are only picked if nothing better
    exists. Empty transcript -> empty list.
    """
    sentences = split_sentences(transcript)
    if not sentences:
        return []
    freq: Counter[str] = Counter()
    for s in sentences:
        freq.update(_content_words(s))
    scored = []
    for i, s in enumerate(sentences):
        score = sum(freq[w] for w in _content_words(s))
        scored.append((score, i, s))
    # Highest score first; ties keep original order.
    scored.sort(key=lambda t: (-t[0], t[1]))
    picked = sorted(scored[:max_sentences], key=lambda t: t[1])
    return [s for _, _, s in picked]


@dataclass
class NotesResult:
    """Outcome of one MeetingNotes.run()."""
    notes_path: Path
    wav_path: Path | None  # None when recording was skipped / empty
    transcript: str
    summary: list[str]
    duration_s: float
    source_label: str


class MeetingNotes:
    """Record -> transcribe -> extractive summary -> dated .md file."""

    def __init__(self, notes_dir: str | Path,
                 summary_sentences: int = 5,
                 keep_wav: bool = True):
        self.notes_dir = Path(notes_dir).expanduser()
        self.notes_dir.mkdir(parents=True, exist_ok=True)
        self.summary_sentences = summary_sentences
        self.keep_wav = keep_wav

    # -- pipeline ----------------------------------------------------------

    def record(self, source: AudioSource,
               duration_s: float | None = None,
               frame_samples: int = 480) -> tuple[bytes, float]:
        """Read from ``source`` until EOF (file double) or ``duration_s``.

        Returns (pcm_bytes, actual_duration_s). A live loopback/mic
        source runs until the caller stops it — pass duration_s for a
        bounded recording, or stop the source from another thread.
        """
        pcm = bytearray()
        read_s = 0.0
        frame_s = frame_samples / SAMPLE_RATE
        try:
            while True:
                if duration_s is not None and read_s >= duration_s:
                    break
                chunk = source.read_frames(frame_samples)
                if not chunk:
                    break
                pcm.extend(chunk)
                read_s += frame_s
        finally:
            try:
                source.close()
            except Exception:
                pass
        return bytes(pcm), min(read_s, len(pcm) / 2 / SAMPLE_RATE)

    def run(self, source: AudioSource, transcribe: TranscribeFn,
            source_label: str = "Meeting",
            duration_s: float | None = None,
            when: datetime | None = None) -> NotesResult:
        """Full pipeline: record, transcribe, summarise, save the .md file.

        ``transcribe`` is ``engine.transcribe_file`` (wav path -> str).
        ``when`` is injectable for tests; defaults to now (local time).
        """
        when = when or datetime.now()
        pcm, actual_s = self.record(source, duration_s=duration_s)
        transcript = ""
        wav_path: Path | None = None
        if pcm:
            stamp = when.strftime("%Y-%m-%d_%H%M%S")
            wav_path = self.notes_dir / f"notes-{stamp}.wav"
            write_pcm_wav(wav_path, pcm)
            try:
                transcript = (transcribe(str(wav_path)) or "").strip()
            except Exception:
                transcript = ""
            if not self.keep_wav and wav_path is not None:
                try:
                    wav_path.unlink()
                except OSError:
                    pass
                wav_path = None
        summary = summarize(transcript, self.summary_sentences)
        notes_path = self._save(transcript, summary, source_label,
                                actual_s, when)
        return NotesResult(notes_path=notes_path, wav_path=wav_path,
                           transcript=transcript, summary=summary,
                           duration_s=actual_s, source_label=source_label)

    # -- output --------------------------------------------------------------

    def _save(self, transcript: str, summary: list[str],
              source_label: str, duration_s: float,
              when: datetime) -> Path:
        """Write the dated .md notes file. Returns its path."""
        stamp = when.strftime("%Y-%m-%d_%H%M%S")
        path = self.notes_dir / f"notes-{stamp}.md"
        date_s = when.strftime("%Y-%m-%d %H:%M")
        mins, secs = divmod(int(round(duration_s)), 60)
        lines = [
            f"# Meeting notes — {date_s}",
            "",
            f"- **Source:** {source_label}",
            f"- **Duration:** {mins}m {secs:02d}s",
            f"- **Recorded locally:** yes (no cloud, no bot)",
            "",
            "## Summary",
            "",
        ]
        if summary:
            lines += [f"- {s}" for s in summary]
        else:
            lines.append("_No summary — transcript was empty._")
        lines += ["", "## Transcript", ""]
        lines.append(transcript if transcript else "_No transcript._")
        lines.append("")
        path.write_text("\n".join(lines), encoding="utf-8")
        return path
