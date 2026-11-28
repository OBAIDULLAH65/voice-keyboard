"""Custom prompt modes (extra feature #7): per-mode instructions.

INTEGRATION (for the coordinator / main.py wiring — do NOT wire here):
  - Config fields (ui/config.py, coordinator-owned): ``modes_file``
    (path; default ``~/.config/voice-keyboard/modes.json``) and
    ``active_mode`` (name; default "ShopMartify"). main.py resolves
    the mode per dictation turn via ``mode_for_app(exe)`` and passes
    it to the cleanup tier.
  - main.py hook point: after transcription — ``mode =
    store.mode_for_app(foreground_exe)`` then the cleanup backend
    runs ``backend.cleanup(text, mode["prompt"])``. RuleBasedCleanup
    is the backend that ships now; TinyLLMCleanup is the documented
    slot for the offline tiny-LLM tier (original feature #7) and
    raises NotImplementedError until that tier lands — no LLM is
    faked here.
  - Zero budget, offline only: JSON file, stdlib only.

Mode schema (all fields optional except ``name``):
  {"name": "ShopMartify", "prompt": "Product names exact, prices in
   dollars, short sentences.", "language": "en", "font": "unicode",
   "hotkey": "Ctrl+Shift+1", "app_exe": "chrome.exe"}
``app_exe`` is the foreground exe the mode auto-switches to ("" means
"no app — this is the default mode"). ``language`` is "bn" | "en" |
"auto"; ``font`` is "unicode" | "sutonnymj" | "auto".

apply_prompt_rules(text, mode) is deterministic prompt-intent rules
for now — it reads intent out of the free-text prompt:
  - "prices in dollars" / "$X.XX" in the prompt -> normalise prices
    to $X.XX ("45 dollars" -> "$45.00", "$45.7" -> "$45.70").
  - "short sentences" -> at most 2 sentences; "N sentences" /
    "two sentences" in the prompt -> at most N sentences.
  - "formal" in the prompt -> sentence-case each sentence and end
    it with a period; "casual" -> leave casing/punctuation alone.
Anything the prompt asks for that has no deterministic rule is left
alone — silently pretending to follow it would be a lie.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Protocol

DEFAULT_MODES_PATH = Path.home() / ".config" / "voice-keyboard" / "modes.json"
DEFAULT_MODE_NAME = "ShopMartify"

SHOPMARTIFY_MODE = {
    "name": "ShopMartify",
    "prompt": ("Product names exact, prices in dollars, short "
               "sentences."),
    "language": "en",
    "font": "unicode",
    "hotkey": "",
    "app_exe": "",
}


# ---------------------------------------------------------------------------
# Mode + store
# ---------------------------------------------------------------------------

@dataclass
class Mode:
    name: str
    prompt: str = ""
    language: str = "auto"      # "bn" | "en" | "auto"
    font: str = "auto"          # "unicode" | "sutonnymj" | "auto"
    hotkey: str = ""
    app_exe: str = ""           # "" = default mode, no app binding

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict) -> "Mode":
        if not isinstance(raw, dict) or not str(raw.get("name", "")).strip():
            raise ValueError("mode needs a non-empty 'name'")
        return cls(
            name=str(raw["name"]).strip(),
            prompt=str(raw.get("prompt", "") or ""),
            language=str(raw.get("language", "auto") or "auto"),
            font=str(raw.get("font", "auto") or "auto"),
            hotkey=str(raw.get("hotkey", "") or ""),
            app_exe=str(raw.get("app_exe", "") or ""),
        )


class ModeStore:
    """JSON-backed store of custom prompt modes.

    Corrupt or missing file -> the built-in ShopMartify default only
    (same fail-safe pattern as ui/config.py). The file is created on
    first save; the directory is created with it.
    """

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else DEFAULT_MODES_PATH
        self._modes: dict[str, Mode] = {}
        self.load()

    # -- persistence ------------------------------------------------------
    def load(self) -> None:
        self._modes = {DEFAULT_MODE_NAME: Mode.from_dict(SHOPMARTIFY_MODE)}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        for item in raw.get("modes", []) or []:
            try:
                mode = Mode.from_dict(item)
            except ValueError:
                continue
            self._modes[mode.name] = mode
        default = raw.get("default")
        if isinstance(default, str) and default in self._modes:
            self._default = default
        else:
            self._default = DEFAULT_MODE_NAME

    def save(self) -> Path:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"default": self.default_name(),
                   "modes": [m.to_dict() for m in self._modes.values()]}
        self.path.write_text(json.dumps(payload, ensure_ascii=False,
                                        indent=2),
                             encoding="utf-8")
        return self.path

    # -- API ---------------------------------------------------------------
    def add_mode(self, mode: Mode | dict) -> Mode:
        """Add or replace (upsert) a mode by name. Returns the stored mode."""
        if isinstance(mode, dict):
            mode = Mode.from_dict(mode)
        if not isinstance(mode, Mode):
            raise TypeError("mode must be a Mode or a dict")
        self._modes[mode.name] = mode
        return mode

    def get_mode(self, name: str) -> Mode | None:
        return self._modes.get(name)

    def list_modes(self) -> list[Mode]:
        return list(self._modes.values())

    def default_name(self) -> str:
        return getattr(self, "_default", DEFAULT_MODE_NAME)

    def default_mode(self) -> Mode:
        return self._modes[self.default_name()]

    def mode_for_app(self, exe: str | None) -> Mode:
        """Mode bound to *exe*, else the default mode.

        Unknown apps fall through to the default — a mode never
        silently fails to apply. Matching is case-insensitive on the
        exe basename.
        """
        exe = (exe or "").strip().lower()
        if exe:
            for mode in self._modes.values():
                if mode.app_exe and mode.app_exe.strip().lower() == exe:
                    return mode
        return self.default_mode()


# ---------------------------------------------------------------------------
# Deterministic prompt-intent rules
# ---------------------------------------------------------------------------

_PRICE_DOLLARS_RE = re.compile(
    r"\$\s*(\d+(?:\.\d{1,2})?)"
    r"|(\d+(?:\.\d{1,2})?)\s*dollars?\b",
    re.IGNORECASE,
)
_WORD_NUMBERS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?।])\s+")


def _format_prices(text: str) -> str:
    """Normalise prices to $X.XX ("45 dollars" -> "$45.00")."""
    def repl(m: re.Match) -> str:
        amount = m.group(1) if m.group(1) is not None else m.group(2)
        return "$%.2f" % float(amount)

    return _PRICE_DOLLARS_RE.sub(repl, text)


def _max_sentences(prompt: str) -> int | None:
    """Sentence cap read out of the prompt, or None."""
    low = prompt.lower()
    m = re.search(r"(\d+)\s+sentences?\b", low)
    if m:
        return max(1, int(m.group(1)))
    for word, num in _WORD_NUMBERS.items():
        if re.search(r"\b%s\s+sentences?\b" % word, low):
            return num
    if "one sentence" in low:
        return 1
    if "short sentences" in low:
        return 2
    return None


def _split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(text.strip())]
    return [p for p in parts if p]


def _formalise(text: str) -> str:
    """Formal marker: sentence-case + terminal period per sentence."""
    out = []
    for sent in _split_sentences(text):
        sent = sent.strip()
        if not sent:
            continue
        sent = sent[0].upper() + sent[1:]
        if sent[-1] not in ".!?।":
            sent += "."
        out.append(sent)
    return " ".join(out)


def apply_prompt_rules(text: str, mode: Mode | dict) -> str:
    """Apply the deterministic rules a mode's prompt asks for.

    Only intents with a real rule are applied (prices, sentence cap,
    formal). Anything else in the prompt is ignored, not pretended.
    """
    if not text:
        return text
    prompt = (mode.prompt if isinstance(mode, Mode)
              else str((mode or {}).get("prompt", "")))
    low = prompt.lower()
    result = text.strip()
    if "dollar" in low or "$x.xx" in low or "prices in $" in low:
        result = _format_prices(result)
    cap = _max_sentences(low)
    if cap is not None:
        result = " ".join(_split_sentences(result)[:cap])
    if "formal" in low:
        result = _formalise(result)
    return result


# ---------------------------------------------------------------------------
# Cleanup backends: rule-based now, tiny-LLM slot for feature #7
# ---------------------------------------------------------------------------

class CleanupBackend(Protocol):
    """Cleanup tier contract: raw transcript + prompt -> cleaned text."""

    def cleanup(self, text: str, prompt: str = "") -> str:
        ...


class RuleBasedCleanup:
    """Deterministic backend: apply_prompt_rules with a prompt-only mode."""

    def cleanup(self, text: str, prompt: str = "") -> str:
        mode = Mode(name="__prompt__", prompt=prompt)
        return apply_prompt_rules(text, mode)


class TinyLLMCleanup:
    """SLOT for the offline tiny-LLM cleanup tier (original feature #7).

    NOT implemented and NOT faked: there is no model loaded here, so
    cleanup() raises NotImplementedError. The tier lands with
    Qwen2.5-0.5B / SmolLM2 via llama.cpp (BUILD-ORDER.md Wave 2, #7);
    when it does, this class loads that model and implements cleanup()
    with the mode's prompt. Until then, callers must use
    RuleBasedCleanup.
    """

    def __init__(self, model_path: str | None = None):
        self.model_path = model_path

    def cleanup(self, text: str, prompt: str = "") -> str:
        raise NotImplementedError(
            "Tiny-LLM cleanup is not built yet (feature #7, Wave 2). "
            "Use RuleBasedCleanup until the offline tiny model lands.")


def get_cleanup_backend(name: str, **kwargs) -> CleanupBackend:
    """Backend by name: "rules" -> RuleBasedCleanup, "tinyllm" -> slot."""
    if name == "rules":
        return RuleBasedCleanup()
    if name == "tinyllm":
        return TinyLLMCleanup(**kwargs)
    raise ValueError("unknown cleanup backend %r (want 'rules'/'tinyllm')"
                     % (name,))
