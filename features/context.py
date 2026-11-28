"""On-screen context (extra feature #4): read the active window so
names land with the spelling that is already on screen.

INTEGRATION (for the coordinator / main.py wiring — do NOT wire here):
  - Config fields (ui/config.py, coordinator-owned):
    ``screen_context_enabled`` bool, DEFAULT False (OPT-IN — this
    reads his screen and must never leave the PC; nothing in this
    module sends anything anywhere, and there is no network call).
  - main.py hook point: after transcription, before review/type — if
    ``screen_context_enabled`` is true, build a ScreenContext,
    ``words = ctx.candidate_words()`` once per dictation turn, then
    ``text = bias_transcript(text, words)``. Cache the word list per
    turn; never re-capture per sentence.
  - Windows only. On Linux get_visible_text() raises NotImplementedError
    — never fake a capture. The pure functions (extract_candidate_words,
    bias_transcript, transliterate) work anywhere and are what the
    tests cover.
  - Zero budget, offline only: UI Automation + Tesseract OCR, both
    free and local. Tesseract is an OPTIONAL fallback — guarded on
    pytesseract + the tesseract binary being present; this module
    installs nothing.

How biasing works (two passes, both word-boundary aware):
  1. Same-script fuzzy pass: a transcript word with difflib ratio
     >= 0.85 against an on-screen word is replaced by the on-screen
     spelling ("ShopMartifi" -> "ShopMartify").
  2. Transliteration pass: Bengali-script windows of 1-3 words are
     transliterated to Latin and compared (ratio >= 0.73, longest
     windows first). This is what fixes a Bengali mishearing of a
     Latin brand name: "সব মার্টিফাই" transliterates to
     "sobomartifai", which matches on-screen "ShopMartify"
     (normalised "shopmartifai") at 0.75 — so the whole span becomes
     "ShopMartify". The threshold is set below the same-script one
     because transliteration keeps Bengali's inherent vowels
     ("সব" -> "sobo"), which cost similarity; a window must still be
     >= 4 transliterated chars and share a >= 4-char block with the
     candidate, and the review dialog shows the result before
     anything is typed.
"""

from __future__ import annotations

import difflib
import re

# ---------------------------------------------------------------------------
# Candidate extraction
# ---------------------------------------------------------------------------

# Capitalised words that are ordinary sentence words, not names.
_STOPLIST = {
    "The", "This", "That", "These", "Those", "And", "But", "For",
    "With", "From", "When", "Where", "Which", "What", "Your", "You",
    "Our", "Their", "There", "Here", "Monday", "Tuesday", "Wednesday",
    "Thursday", "Friday", "Saturday", "Sunday", "January", "February",
    "March", "April", "May", "June", "July", "August", "September",
    "October", "November", "December",
}

_LATIN_WORD_RE = re.compile(
    r"[A-Za-z][A-Za-z0-9]*(?:'[A-Za-z]+)?"  # ShopMartify, TIMEMORE, S3
    r"|\d+[A-Za-z][A-Za-z0-9]*"             # 70mai, 4S (digit-first names)
)

MAX_CANDIDATES = 50


def _is_candidate(word: str) -> bool:
    """Is this Latin-script token plausibly a name/brand?"""
    w = word.strip("'")
    if len(w) < 2:
        return False
    if w in _STOPLIST:
        return False
    if any(c.isdigit() for c in w) and any(c.isalpha() for c in w):
        # 70mai, A810S, T800E, S3, 4S — digit + letter mixes are model
        # names. Checked before the ALL-CAPS branch: "S3".isupper()
        # is True, but it is not an ALL-CAPS word.
        return len(w) >= 2
    if w.isupper():
        # ALL-CAPS: TIMEMORE, HAYLOU, ANC. All letters, len >= 2.
        return w.isalpha()
    if w[0].isupper() and any(c.isupper() for c in w[1:]):
        # Mixed case: ShopMartify, SoundPEATS.
        return True
    if w[0].isupper() and w[1:].islower() and len(w) >= 3:
        # Plain Capitalised word: a proper-noun candidate.
        return True
    return False


def extract_candidate_words(text: str) -> list[str]:
    """Plausible proper nouns / brand names from visible text.

    Tokenises Latin-script words, keeps ALL-CAPS words, mixed-case
    words, digit-letter model names and Capitalised words; dedupes
    preserving first-seen order; caps at 50. Bengali-script words
    are never candidates — Bengali has no capital letters, so case
    cannot tell a name from an ordinary word.
    """
    if not text:
        return []
    seen: dict[str, None] = {}
    for m in _LATIN_WORD_RE.finditer(text):
        word = m.group(0)
        if word.lower().endswith("'s"):
            word = word[:-2]
        word = word.rstrip("'")
        if _is_candidate(word):
            seen.setdefault(word, None)
        if len(seen) >= MAX_CANDIDATES:
            break
    return list(seen)


# ---------------------------------------------------------------------------
# Bengali -> Latin transliteration (for the bias pass only)
# ---------------------------------------------------------------------------

_BN_CONSONANTS = {
    "ক": "k", "খ": "kh", "গ": "g", "ঘ": "gh", "ঙ": "ng",
    "চ": "c", "ছ": "ch", "জ": "j", "ঝ": "jh", "ঞ": "n",
    "ট": "t", "ঠ": "th", "ড": "d", "ঢ": "dh", "ণ": "n",
    "ত": "t", "থ": "th", "দ": "d", "ধ": "dh", "ন": "n",
    "প": "p", "ফ": "f", "ব": "b", "ভ": "bh", "ম": "m",
    "য": "y", "র": "r", "ল": "l", "শ": "sh", "ষ": "sh",
    "স": "s", "হ": "h", "ড়": "r", "ঢ়": "rh", "য়": "y",
}
_BN_VOWELS = {
    "অ": "o", "আ": "a", "ই": "i", "ঈ": "i", "উ": "u", "ঊ": "u",
    "ঋ": "ri", "এ": "e", "ঐ": "oi", "ও": "o", "ঔ": "ou",
}
# Dependent vowel signs: replace the consonant's inherent vowel.
_BN_SIGNS = {
    "া": "a", "ি": "i", "ী": "i", "ু": "u", "ূ": "u",
    "ৃ": "ri", "ে": "e", "ৈ": "oi", "ো": "o", "ৌ": "ou",
}
_BN_INHERENT = "o"  # Bengali consonants carry an inherent "o".
_VIRAMA = "্"
_ANUSVARA = "ং"
_VISARGA = "ঃ"
_CHANDRABINDU = "ঁ"


def transliterate_bn(text: str) -> str:
    """Rough Bengali-script -> Latin transliteration.

    Good enough for fuzzy matching against Latin brand names, not a
    general romaniser: consonants carry inherent "o", a virama drops
    it, a vowel sign replaces it. Inherent vowels are kept, even
    word-finally ("সব" -> "sobo", "শপমার্টিফাই" -> "shopomartifai");
    the bias pass's threshold absorbs that. "মার্টিফাই" -> "martifai".
    """
    out: list[str] = []
    for ch in text:
        if ch in _BN_CONSONANTS:
            out.append(_BN_CONSONANTS[ch])
            out.append(_BN_INHERENT)
        elif ch in _BN_VOWELS:
            out.append(_BN_VOWELS[ch])
        elif ch in _BN_SIGNS:
            if out:
                out[-1] = _BN_SIGNS[ch]
            else:
                out.append(_BN_SIGNS[ch])
        elif ch == _VIRAMA:
            if out and out[-1] == _BN_INHERENT:
                out.pop()
        elif ch == _ANUSVARA:
            out.append("ng")
        elif ch == _VISARGA:
            out.append("h")
        elif ch == _CHANDRABINDU:
            continue
        elif "০" <= ch <= "৯":
            out.append(str(ord(ch) - ord("০")))
        elif ch.isspace():
            out.append(" ")
        # Any other character (punctuation, Latin) is dropped here;
        # the bias pass only feeds Bengali-script tokens to this.
    return "".join(out)


def _normalise_latin(word: str) -> str:
    """Lowercase + fold the spelling variants the bias pass ignores."""
    return word.lower().replace("ph", "f").replace("y", "i")


# ---------------------------------------------------------------------------
# Biasing
# ---------------------------------------------------------------------------

_BN_WORD_RE = re.compile(r"[\u0980-\u09FF]+")
_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*|[\u0980-\u09FF]+|\d+")

def _is_distinctive(word: str) -> bool:
    """Is this candidate distinctive enough for the fuzzy pass?

    ALL-CAPS, mixed-case and digit-letter names are distinctive:
    a transcript word near "TIMEMORE" or "ShopMartify" is almost
    certainly that name misheard. Plain Capitalised words ("Grinder",
    "Price") are NOT — the transcript word "grinder" is usually just
    the ordinary word, and "fixing" it to "Grinder" would be a false
    positive. Plain Capitalised candidates still work in the
    transliteration pass, where a Bengali mishearing ("মারিয়া") can
    only plausibly be the name "Maria".
    """
    w = word.strip("'")
    if any(c.isdigit() for c in w) and any(c.isalpha() for c in w):
        return True
    if w.isupper() and w.isalpha():
        return True
    return w[0].isupper() and any(c.isupper() for c in w[1:])


FUZZY_RATIO = 0.85       # same-script pass
TRANSLIT_RATIO = 0.73    # transliteration pass (see module docstring)
_MIN_COMMON_BLOCK = 4    # transliteration pass needs a >= 4-char match


def _ratio(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b).ratio()


def _longest_common_block(a: str, b: str) -> int:
    m = difflib.SequenceMatcher(None, a, b).find_longest_match(0, len(a), 0, len(b))
    return m.size


def bias_transcript(transcript: str, words: list[str]) -> str:
    """Replace near-matches in *transcript* with on-screen spellings.

    *words* is the candidate list from extract_candidate_words().
    Word-boundary aware: replacements happen on whole tokens (or a
    whole 1-3 token Bengali span), never inside a longer word.
    Returns the transcript unchanged when there is nothing to fix.
    """
    if not transcript or not words:
        return transcript
    tokens = [(m.start(), m.end(), m.group(0))
              for m in _TOKEN_RE.finditer(transcript)]
    if not tokens:
        return transcript

    # Replacement plan: token-index -> (end_index_exclusive, replacement).
    plan: dict[int, tuple[int, str]] = {}

    for cand in words:
        cand_norm = _normalise_latin(cand)

        # Pass 1: same-script fuzzy match, one token at a time.
        # Only distinctive candidates: a plain Capitalised word would
        # "fix" ordinary words ("grinder" -> "Grinder"). Pass 2 below
        # still runs for every candidate.
        if _is_distinctive(cand):
            for idx, (_, _, tok) in enumerate(tokens):
                if idx in plan:
                    continue
                if _BN_WORD_RE.fullmatch(tok):
                    continue
                if tok == cand:
                    continue
                if len(tok) > len(cand) and cand.lower() in tok.lower():
                    # The token already contains the whole candidate plus
                    # extra characters ("ShopMartifyX") — a different,
                    # longer word, not a misspelling of the candidate.
                    continue
                if _ratio(tok.lower(), cand.lower()) >= FUZZY_RATIO:
                    plan[idx] = (idx + 1, cand)

        # Pass 2: transliteration windows (longest first) over
        # consecutive Bengali-script tokens.
        for width in (3, 2, 1):
            for start in range(0, len(tokens) - width + 1):
                if any(i in plan for i in range(start, start + width)):
                    continue
                window = tokens[start:start + width]
                if not all(_BN_WORD_RE.fullmatch(t) for _, _, t in window):
                    continue
                joined = " ".join(t for _, _, t in window)
                trans = _normalise_latin(
                    transliterate_bn(joined).replace(" ", ""))
                if len(trans) < 4 or len(cand_norm) < 4:
                    continue
                if (_ratio(trans, cand_norm) >= TRANSLIT_RATIO
                        and _longest_common_block(trans, cand_norm)
                        >= _MIN_COMMON_BLOCK):
                    plan[start] = (start + width, cand)

    if not plan:
        return transcript
    out: list[str] = []
    cursor = 0
    i = 0
    while i < len(tokens):
        if i in plan:
            end_idx, replacement = plan[i]
            out.append(transcript[cursor:tokens[i][0]])
            out.append(replacement)
            cursor = tokens[end_idx - 1][1]
            i = end_idx
        else:
            i += 1
    out.append(transcript[cursor:])
    return "".join(out)


# ---------------------------------------------------------------------------
# Screen capture (Windows only; lazy imports; never faked on Linux)
# ---------------------------------------------------------------------------

class ScreenContext:
    """On-screen context for one dictation turn. OPT-IN, local-only.

    ``enabled`` must be True for any capture to run (default False).
    On Linux, get_visible_text() raises NotImplementedError — screen
    capture is a Windows feature here, and a fake capture would be
    worse than none. On Windows it tries UI Automation text first
    (reads the text of the foreground window's controls), then
    Tesseract OCR on a screenshot if pytesseract + the tesseract
    binary are present; if neither works it raises RuntimeError with
    a plain message. Nothing leaves the PC.
    """

    def __init__(self, enabled: bool = False):
        self.enabled = enabled

    # -- capture --------------------------------------------------------
    def get_visible_text(self) -> str:
        """Text currently visible in the foreground window.

        Raises NotImplementedError on non-Windows, RuntimeError when
        no capture method is available on Windows.
        """
        if not self.enabled:
            raise RuntimeError(
                "Screen context is off (opt-in). Enable it first.")
        import sys

        if sys.platform != "win32":
            raise NotImplementedError(
                "Screen capture is Windows-only; this PC is not "
                "Windows, so no screen text can be read.")
        text = self._uia_text_windows()
        if text.strip():
            return text
        text = self._ocr_text_windows()
        if text.strip():
            return text
        raise RuntimeError(
            "Could not read the screen: UI Automation found no text "
            "and Tesseract OCR is not available. Install Tesseract "
            "(free, https://github.com/UB-Mannheim/tesseract/wiki) "
            "for the OCR fallback.")

    def _uia_text_windows(self) -> str:
        """Foreground-window text via Windows UI Automation (lazy).

        Late-bound COM (no generated type library needed): the UIA
        root object is created by CLSID and patterns are fetched by
        their numeric IDs (Text 10014, Value 10002).
        """
        try:
            import win32gui
        except ImportError:
            return ""
        try:
            import comtypes.client  # type: ignore
        except ImportError:
            return ""
        try:
            hwnd = win32gui.GetForegroundWindow()
            if not hwnd:
                return ""
            uia = comtypes.client.CreateObject(
                "{ff48dba4-60ef-4201-aa87-54103eef594e}")
            element = uia.ElementFromHandle(hwnd)
            return self._uia_collect_text(uia, element)
        except Exception:
            return ""

    @staticmethod
    def _uia_collect_text(uia, element, depth: int = 0) -> str:
        """Walk the UIA tree collecting Text / Value / Name strings."""
        if element is None or depth > 6:
            return ""
        parts: list[str] = []
        try:
            for pattern_id in (10014, 10002):  # Text, Value
                try:
                    pattern = element.GetCurrentPattern(pattern_id)
                except Exception:
                    continue
                try:
                    txt = (pattern.DocumentRange.GetText(-1)
                           if pattern_id == 10014 else pattern.Value)
                except Exception:
                    continue
                if txt:
                    parts.append(txt)
            try:
                name = element.CurrentName
                if name:
                    parts.append(name)
            except Exception:
                pass
            walker = uia.CreateTreeWalker(uia.CreateTrueCondition())
            child = walker.GetFirstChildElement(element)
            while child is not None:
                parts.append(ScreenContext._uia_collect_text(
                    uia, child, depth + 1))
                child = walker.GetNextSiblingElement(child)
        except Exception:
            pass
        return "\n".join(p for p in parts if p and p.strip())

    @staticmethod
    def _ocr_text_windows() -> str:
        """Screenshot + Tesseract OCR fallback (both must be present)."""
        try:
            import pytesseract  # type: ignore
            from PIL import ImageGrab  # type: ignore
        except ImportError:
            return ""
        try:
            image = ImageGrab.grab()
            return pytesseract.image_to_string(image) or ""
        except Exception:
            return ""

    # -- convenience ------------------------------------------------------
    def candidate_words(self) -> list[str]:
        """On-screen candidate words for this turn (capture + extract)."""
        return extract_candidate_words(self.get_visible_text())

    def bias(self, transcript: str) -> str:
        """Capture once, then bias *transcript* with what is on screen."""
        return bias_transcript(transcript, self.candidate_words())
