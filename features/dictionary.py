"""Voice-keyboard dictionary / hotwords store (features #1 and #4 shared store).

Pure stdlib — no Qt, no torch — so it imports and tests anywhere
(including this Linux VM and the Windows app).

INTEGRATION (for the coordinator — this module does NOT wire itself in):
  Config fields needed (ui/config.py DEFAULTS):
    - ``dictionary_path`` (str, default ""): path to dictionary.json;
      "" means the default ``~/.config/voice-keyboard/dictionary.json``
      (Windows: %APPDATA%/VoiceKeyboard/dictionary.json — coordinator
      to pick the platform path the same way config.py does).
    - ``dictionary_enabled`` (bool, default True): master switch for
      hotwords + post-processing.
    - ``dictionary_hotwords`` (bool, default True): feed
      ``hotwords_string()`` to faster-whisper as the ``hotwords``
      decode parameter (engine/factory.py, where the model is built).
  main.py hook points:
    - In ``on_transcript_ready`` (before ReviewDialog opens):
      ``text = dictionary.apply_hotwords(text)`` so the user reviews
      the corrected text, not the raw mishearing.
    - In the review/correction flow (feature #6 "thik koro"):
      ``dictionary.learn_from_correction(misheard, correct)`` when the
      user fixes a word, so the fix sticks next time.
    - At startup: one ``Dictionary()`` instance shared by the engine
      (hotwords), the review flow (apply_hotwords) and the vocab
      import UI (features/vocab_import.py).
  Settings UI: a "Vocabulary" section — Import button (calls
  features/vocab_import.py), word list with add/remove, toggle above.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

DEFAULT_PATH = Path.home() / ".config" / "voice-keyboard" / "dictionary.json"

# Mishearings the engine is known to produce for Mim's own brand name.
# (From real video reports: "ShopMartify" heard as "Show Go. Modify",
# "Shop Motifi".) These ship built-in so the fix works even before the
# user corrects anything once; user corrections extend the same map
# via learn_from_correction().
BUILTIN_MISHEARINGS = {
    "সব মার্টিফাই": "ShopMartify",
    "সবমার্টিফাই": "ShopMartify",
    "শপ মার্টিফাই": "ShopMartify",
    "শপমার্টিফাই": "ShopMartify",
    "shop martify": "ShopMartify",
    "shopmartify": "ShopMartify",
    "show go modify": "ShopMartify",
    "show go. modify": "ShopMartify",
    "shop motifi": "ShopMartify",
    "shopmodify": "ShopMartify",
}


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())


def _key(word: str) -> str:
    return word.strip().lower()


def _is_brand_like(word: str) -> bool:
    """True for words whose exact casing matters (brands / models).

    A word is brand-like when it has an internal capital (SoundPEATS,
    ShopMartify), is all-caps (TIMEMORE, HAYLOU), mixes letters and
    digits (70mai, A810S, MHW-3BOMBER), or is a known multi-word brand
    phrase. Plain words ("smartwatch", "coffee") are NOT brand-like:
    case-fixing those mid-sentence would be wrong.
    """
    w = word.strip()
    if not w:
        return False
    if any(ch.isdigit() for ch in w):
        return True
    letters = [c for c in w if c.isalpha()]
    if letters and all(c.isupper() for c in letters) and len(letters) >= 2:
        return True
    if any(c.isupper() for c in w[1:]):
        return True
    return False


class Dictionary:
    """JSON-backed dictionary / hotwords store.

    Entry shape: {"word", "spelling", "source", "learned_at", "count"}
    plus an optional "mishearings" list (words the engine heard instead
    of this one, learned from corrections). Entries are keyed
    case-insensitively by word; the stored ``word`` keeps its canonical
    casing (e.g. "SoundPEATS", "TIMEMORE").
    """

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path).expanduser() if path is not None else DEFAULT_PATH
        self._words: dict[str, dict] = {}
        self._load()

    # -- persistence ---------------------------------------------------
    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._words = {}
            return
        entries = raw.get("words", []) if isinstance(raw, dict) else raw
        if not isinstance(entries, list):
            self._words = {}
            return
        for e in entries:
            if isinstance(e, dict) and e.get("word"):
                self._words[_key(str(e["word"]))] = {
                    "word": str(e["word"]),
                    "spelling": e.get("spelling"),
                    "source": e.get("source", "manual"),
                    "learned_at": e.get("learned_at", _now_iso()),
                    "count": int(e.get("count", 1) or 1),
                    "mishearings": list(e.get("mishearings") or []),
                }

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {"version": 1, "words": sorted(
            self._words.values(), key=lambda e: e["word"].lower())}
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        tmp.replace(self.path)

    # -- API -----------------------------------------------------------
    def add(self, word: str, spelling: str | None = None,
            source: str = "manual") -> bool:
        """Add *word*. Returns True if it was new, False if already known.

        Re-adding a known word bumps its count (and fills in a spelling
        when one is now given). Persists on every call.
        """
        word = (word or "").strip()
        if not word:
            return False
        k = _key(word)
        if k in self._words:
            entry = self._words[k]
            entry["count"] = int(entry.get("count", 1)) + 1
            if spelling and not entry.get("spelling"):
                entry["spelling"] = spelling
            # Canonical casing: an all-caps spelling is often just
            # title shouting ("SOUNDPEATS" in a listing title), while a
            # mixed-case spelling is the brand's real styling
            # ("SoundPEATS"). Prefer the mixed-case form when one shows
            # up; never downgrade a mixed-case word to all-caps.
            existing = entry["word"]
            ex_letters = [c for c in existing if c.isalpha()]
            new_letters = [c for c in word if c.isalpha()]
            if (ex_letters and all(c.isupper() for c in ex_letters)
                    and new_letters and any(c.islower() for c in new_letters)):
                entry["word"] = word
            self._save()
            return False
        self._words[k] = {
            "word": word,
            "spelling": spelling,
            "source": source,
            "learned_at": _now_iso(),
            "count": 1,
            "mishearings": [],
        }
        self._save()
        return True

    def learn_from_correction(self, misheard: str, correct: str) -> bool:
        """Learn that *misheard* was really *correct*.

        Adds the correct word (source="correction") and records the
        mishearing, so apply_hotwords() fixes it next time. Returns True
        if the correct word was new to the dictionary.
        """
        correct = (correct or "").strip()
        misheard = (misheard or "").strip()
        if not correct or not misheard or _key(misheard) == _key(correct):
            return False
        is_new = self.add(correct, source="correction")
        entry = self._words[_key(correct)]
        if misheard not in entry["mishearings"]:
            entry["mishearings"].append(misheard)
            self._save()
        return is_new

    def lookup(self, word: str) -> dict | None:
        """Entry for *word* (case-insensitive), or None."""
        if not word:
            return None
        entry = self._words.get(_key(word))
        return dict(entry) if entry else None

    def all_words(self) -> list[dict]:
        """All entries, sorted alphabetically (case-insensitive)."""
        return [dict(e) for e in sorted(self._words.values(),
                                        key=lambda e: e["word"].lower())]

    def remove(self, word: str) -> bool:
        """Remove *word*. Returns True if it was present. Persists."""
        k = _key(word) if word else ""
        if k in self._words:
            del self._words[k]
            self._save()
            return True
        return False

    def hotwords_string(self) -> str:
        """Comma-separated words for faster-whisper's ``hotwords`` param."""
        return ", ".join(e["word"] for e in self.all_words())

    def __len__(self) -> int:
        return len(self._words)

    def __contains__(self, word: str) -> bool:
        return bool(word) and _key(word) in self._words

    # -- post-processing ------------------------------------------------
    def _mishearing_map(self) -> dict[str, str]:
        mapping = dict(BUILTIN_MISHEARINGS)
        for entry in self._words.values():
            for m in entry.get("mishearings") or []:
                mapping.setdefault(m.lower(), entry["word"])
        return mapping

    def apply_hotwords(self, text: str) -> str:
        """Fix known mishearings / brand casing in a transcript.

        Case-insensitive, word-boundary aware. Fixes e.g.
        "সব মার্টিফাই" -> "ShopMartify", "soundpeats" -> "SoundPEATS",
        "timemore" -> "TIMEMORE". Plain words are left alone.
        """
        if not text:
            return text
        out = text
        # 1. Known misheard phrases -> correct word (longest first).
        for misheard, correct in sorted(
                self._mishearing_map().items(), key=lambda kv: -len(kv[0])):
            pattern = re.compile(r"(?<!\w)" + re.escape(misheard) + r"(?!\w)",
                                 re.IGNORECASE)
            out = pattern.sub(correct, out)
        # 2. Brand-like words: fix the casing of any case-variant.
        for entry in self.all_words():
            word = entry["word"]
            if not _is_brand_like(word):
                continue
            pattern = re.compile(r"(?<!\w)" + re.escape(word) + r"(?!\w)",
                                 re.IGNORECASE)
            out = pattern.sub(lambda m: word if m.group(0) != word else m.group(0),
                              out)
        return out
