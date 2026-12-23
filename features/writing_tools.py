"""Offline writing tools: tone, style guide, snippets, analytics,
citation generator, essay structure check.

Grammarly-parity features that need no AI and no network (owner
direction 2026-12-22: teach the offline engine, Muse manually
acts as teacher). Everything here is deterministic rule/lexicon
work, accept-only in spirit: tools report, they never rewrite
text by themselves. Snippet expansion returns text for the caller
to insert only on explicit user action.

Honest limits: tone is lexicon-based signal detection, not
understanding; sarcasm/irony and subtle register shifts will be
missed. Citation formatting covers the common APA/MLA/Chicago
shapes for books, journal articles and web pages, not every
edge case of the full style manuals.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------- tone
# Signal lexicons, Bengali + English. Each tone dimension is
# scored independently; a text can be formal AND urgent.
_TONE_LEXICON: dict[str, dict[str, tuple[str, ...]]] = {
    "formal": {
        "bn": ("মহোদয়", "জনাব", "বিনীত", "নিবেদন", "অনুগ্রহপূর্বক",
               "সদয়", "অবগতির জন্য", "যথাবিহিত", "আদেশক্রমে",
               "কর্তৃপক্ষ", "মহাপরিচালক", "স্মারক", "বিষয়ঃ",
               "আপনার বিশ্বস্ত", "ধন্যবাদান্তে"),
        "en": ("dear sir", "dear madam", "sincerely", "regards",
               "hereby", "furthermore", "moreover", "therefore",
               "consequently", "in accordance with", "please be advised",
               "to whom it may concern", "yours faithfully"),
    },
    "informal": {
        "bn": ("আরে", "ইয়ার", "দোস্ত", "হুম", "আচ্ছা ঠিক আছে",
               "যাই হোক", "মানে", "তো", "না কি", "হ্যাঁ রে",
               "কিরে", "কী রে", "বন্ধু"),
        "en": ("hey", "yeah", "gonna", "wanna", "kinda", "sorta",
               "stuff", "cool", "awesome", "btw", "lol", "haha",
               "you know", "a lot of"),
    },
    "polite": {
        "bn": ("দয়া করে", "অনুগ্রহ করে", "ধন্যবাদ", "কৃতজ্ঞ",
               "যদি সম্ভব হয়", "মাফ করবেন", "ক্ষমা করবেন",
               "আপনার সুবিধামতো", "সময় হলে"),
        "en": ("please", "thank you", "thanks", "grateful",
               "appreciate", "if possible", "sorry to bother",
               "at your convenience", "kindly", "would you mind"),
    },
    "rude": {
        "bn": ("তুই", "চুপ কর", "বাজে", "ফালতু", "বোকা", "গাধা",
               "অকর্মা", "লজ্জা করে না", "কী ভেবেছিস"),
        "en": ("stupid", "idiot", "shut up", "useless", "dumb",
               "nonsense", "whatever", "you always", "you never"),
    },
    "friendly": {
        "bn": ("ভালোবাসা", "শুভেচ্ছা", "অভিনন্দন", "খুশি হলাম",
               "ভালো থেকো", "যত্ন নিও", "মিস করি", "প্রিয়"),
        "en": ("happy", "glad", "congratulations", "best wishes",
               "take care", "miss you", "lovely", "wonderful",
               "hope you are well"),
    },
    "urgent": {
        "bn": ("জরুরি", "অবিলম্বে", "এখনই", "তাড়াতাড়ি", "শীঘ্রই",
               "আজকের মধ্যেই", "দেরি করবেন না", "অতি জরুরি"),
        "en": ("urgent", "immediately", "as soon as possible",
               "asap", "right away", "deadline today",
               "do not delay", "at once"),
    },
    "confident": {
        "bn": ("অবশ্যই", "নিশ্চিতভাবে", "আমি জানি", "স্পষ্টতই",
               "কোনো সন্দেহ নেই", "প্রমাণিত"),
        "en": ("certainly", "definitely", "clearly", "i know",
               "without doubt", "proven", "will deliver"),
    },
    "uncertain": {
        "bn": ("হয়তো", "সম্ভবত", "মনে হয়", "ঠিক জানি না",
               "হতে পারে", "বোধহয়", "কী জানি"),
        "en": ("maybe", "perhaps", "probably", "i think",
               "not sure", "might be", "possibly", "i guess"),
    },
}

TONE_LABELS_BN = {
    "formal": "আনুষ্ঠানিক", "informal": "অনানুষ্ঠানিক",
    "polite": "ভদ্র", "rude": "রুক্ষ", "friendly": "বন্ধুত্বপূর্ণ",
    "urgent": "জরুরি", "confident": "আত্মবিশ্বাসী",
    "uncertain": "অনিশ্চিত", "neutral": "নিরপেক্ষ",
}


@dataclass
class ToneResult:
    scores: dict[str, int]          # tone -> signal count
    dominant: str                   # strongest tone or "neutral"
    signals: dict[str, list[str]]   # tone -> matched phrases
    exclamations: int = 0
    questions: int = 0
    caps_ratio: float = 0.0         # shouting signal (English)

    def label_bn(self) -> str:
        return TONE_LABELS_BN.get(self.dominant, self.dominant)

    def summary_bn(self) -> str:
        parts = [f"{TONE_LABELS_BN.get(t, t)} ({n})"
                 for t, n in sorted(self.scores.items(),
                                    key=lambda kv: -kv[1]) if n]
        return " · ".join(parts) if parts else "নিরপেক্ষ"


def detect_tone(text: str) -> ToneResult:
    """Lexicon signal detection, bn+en mixed text fine."""
    low = text.lower()
    scores: dict[str, int] = {}
    signals: dict[str, list[str]] = {}
    for tone, langs in _TONE_LEXICON.items():
        hits: list[str] = []
        for phrase in langs["bn"] + langs["en"]:
            if phrase.lower() in low:
                hits.append(phrase)
        if hits:
            scores[tone] = len(hits)
            signals[tone] = hits
    # Address-form register: আপনি/তুমি/তুই is a strong bn signal.
    if re.search(r"\bআপনি\b|\bআপনার\b", text):
        scores["formal"] = scores.get("formal", 0) + 1
        signals.setdefault("formal", []).append("আপনি")
    if re.search(r"\bতুই\b|\bতোর\b", text):
        scores["informal"] = scores.get("informal", 0) + 1
        signals.setdefault("informal", []).append("তুই")
    letters = [c for c in text if c.isalpha() and c.isascii()]
    caps = (sum(1 for c in letters if c.isupper()) / len(letters)
            if letters else 0.0)
    if caps > 0.6 and len(letters) >= 10:
        scores["urgent"] = scores.get("urgent", 0) + 1
        signals.setdefault("urgent", []).append("ALL CAPS")
    dominant = (max(scores, key=lambda t: scores[t])
                if scores else "neutral")
    return ToneResult(scores, dominant, signals,
                      text.count("!") + text.count("！"),
                      text.count("?"),
                      round(caps, 2))


# ---------------------------------------------------------- style guide
@dataclass
class StyleRule:
    avoid: str
    prefer: str = ""        # "" = just warn, no replacement
    note: str = ""


@dataclass
class StyleGuide:
    """User/team word rules: prefer X, avoid Y. Warning only."""
    rules: list[StyleRule] = field(default_factory=list)

    def add(self, avoid: str, prefer: str = "", note: str = ""):
        self.rules = [r for r in self.rules
                      if r.avoid.lower() != avoid.lower()]
        self.rules.append(StyleRule(avoid, prefer, note))

    def check(self, text: str) -> list[dict]:
        out = []
        for rule in self.rules:
            for m in re.finditer(re.escape(rule.avoid), text,
                                 re.IGNORECASE):
                if m.start() and text[m.start() - 1].isalnum():
                    continue
                out.append({
                    "start": m.start(), "end": m.end(),
                    "word": text[m.start():m.end()],
                    "kind": "style-guide", "severity": "warning",
                    "suggestions": [rule.prefer] if rule.prefer else [],
                    "explanation": rule.note or
                    (f"Style guide অনুযায়ী ‘{rule.prefer}’ ব্যবহার করুন।"
                     if rule.prefer else
                     "Style guide অনুযায়ী এই শব্দটি এড়িয়ে চলুন।"),
                })
        return sorted(out, key=lambda d: d["start"])

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(
            [vars(r) for r in self.rules], ensure_ascii=False,
            indent=1), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "StyleGuide":
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            return cls([StyleRule(**d) for d in data])
        except Exception:
            return cls()


# ------------------------------------------------------------- snippets
@dataclass
class Snippets:
    """Saved text shortcuts: /dhonnobad -> full paragraph.
    Expansion is returned, never auto-inserted by this module."""
    items: dict[str, str] = field(default_factory=dict)

    def add(self, shortcut: str, text: str) -> None:
        self.items[shortcut.lstrip("/").lower()] = text

    def expand(self, shortcut: str) -> str | None:
        return self.items.get(shortcut.lstrip("/").lower())

    def expand_in_text(self, text: str) -> str:
        def _sub(m):
            return self.items.get(m.group(1).lower(), m.group(0))
        return re.sub(r"/([\w\-]+)", _sub, text)

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.items,
                                         ensure_ascii=False, indent=1),
                              encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "Snippets":
        try:
            return cls(json.loads(
                Path(path).read_text(encoding="utf-8")))
        except Exception:
            return cls()


# ------------------------------------------------------------ analytics
@dataclass
class WritingAnalytics:
    """Counts over time; caller records one entry per check.
    Stored locally only (privacy), JSON file."""
    entries: list[dict] = field(default_factory=list)

    def record(self, text: str, issues: list, day: str) -> None:
        words = len(re.findall(r"\S+", text))
        kinds = Counter(getattr(i, "kind", "other") for i in issues)
        self.entries.append({"day": day, "words": words,
                             "issues": len(issues),
                             "kinds": dict(kinds)})

    def summary(self) -> dict:
        if not self.entries:
            return {"checks": 0, "words": 0, "issues": 0,
                    "errors_per_100_words": 0.0, "top_kinds": [],
                    "days": 0}
        words = sum(e["words"] for e in self.entries)
        issues = sum(e["issues"] for e in self.entries)
        kinds: Counter = Counter()
        for e in self.entries:
            kinds.update(e["kinds"])
        return {
            "checks": len(self.entries), "words": words,
            "issues": issues,
            "errors_per_100_words":
                round(100 * issues / words, 2) if words else 0.0,
            "top_kinds": kinds.most_common(5),
            "days": len({e["day"] for e in self.entries}),
        }

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.entries,
                                         ensure_ascii=False),
                              encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "WritingAnalytics":
        try:
            return cls(json.loads(
                Path(path).read_text(encoding="utf-8")))
        except Exception:
            return cls()


# ------------------------------------------------------------- citation
def _initials(author: str) -> str:
    parts = author.replace(",", " ").split()
    return " ".join(p[0].upper() + "." for p in parts[:-1]) \
        if len(parts) > 1 else ""


def citation(style: str, kind: str, author: str, title: str,
             year: str = "", publisher: str = "", journal: str = "",
             volume: str = "", pages: str = "", url: str = "",
             accessed: str = "") -> str:
    """APA / MLA / Chicago for book, journal, web. Common shapes."""
    style = style.lower()
    last = author.split()[-1] if author.split() else author
    if style == "apa":
        who = f"{last}, {_initials(author)}".rstrip(", ")
        head = f"{who} ({year}). " if year else f"{who}. "
        if kind == "journal":
            return (f"{head}{title}. {journal}, {volume}, "
                    f"{pages}.").replace(", ,", ",").strip()
        if kind == "web":
            return f"{head}{title}. {url}".strip()
        return f"{head}{title}. {publisher}.".replace("..", ".")
    if style == "mla":
        who = f"{last}, {' '.join(author.split()[:-1])}".rstrip(", ")
        if kind == "journal":
            return (f"{who}. “{title}.” {journal}, vol. {volume}, "
                    f"{year}, pp. {pages}.")
        if kind == "web":
            return f"{who}. “{title}.” {url}. Accessed {accessed}."
        return f"{who}. {title}. {publisher}, {year}."
    if style == "chicago":
        who = f"{last}, {' '.join(author.split()[:-1])}".rstrip(", ")
        if kind == "journal":
            return (f"{who}. “{title}.” {journal} {volume} "
                    f"({year}): {pages}.")
        if kind == "web":
            return f"{who}. “{title}.” {url}."
        return f"{who}. {title}. {publisher}, {year}."
    raise ValueError(f"unknown style: {style}")


# --------------------------------------------------------- essay check
_INTRO_SIGNALS = ("ভূমিকা", "এই রচনায়", "আলোচনা করা হবে",
                  "in this essay", "this essay", "introduction")
_CONCL_SIGNALS = ("উপসংহার", "পরিশেষে", "সবশেষে", "অতএব বলা যায়",
                  "in conclusion", "to conclude", "finally,")
_TRANSITIONS = ("প্রথমত", "দ্বিতীয়ত", "এছাড়া", "অন্যদিকে", "তবে",
                "সুতরাং", "firstly", "secondly", "however",
                "moreover", "therefore", "on the other hand")


def essay_check(text: str) -> dict:
    """Structure signals only — not grading. Reports what is
    present/missing so the writer can fix it."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text)
             if p.strip()]
    low = text.lower()
    words = len(re.findall(r"\S+", text))
    sentences = [s for s in re.split(r"[।.!?]+", text) if s.strip()]
    return {
        "paragraphs": len(paras),
        "words": words,
        "sentences": len(sentences),
        "avg_paragraph_words":
            round(words / len(paras), 1) if paras else 0,
        "has_intro_signal": any(s in low for s in _INTRO_SIGNALS),
        "has_conclusion_signal":
            any(s in low for s in _CONCL_SIGNALS),
        "transitions_found":
            [t for t in _TRANSITIONS if t in low],
        "warnings_bn": _essay_warnings(paras, words, low),
    }


def _essay_warnings(paras, words, low) -> list[str]:
    out = []
    if len(paras) < 3 and words >= 150:
        out.append("অনুচ্ছেদ কম — ভূমিকা, মূল অংশ, উপসংহার "
                   "আলাদা অনুচ্ছেদে লিখুন।")
    if words >= 150 and not any(s in low for s in _CONCL_SIGNALS):
        out.append("উপসংহারের ইঙ্গিত পাওয়া যায়নি।")
    if words >= 300 and not any(t in low for t in _TRANSITIONS):
        out.append("সংযোগকারী শব্দ (প্রথমত/তবে/সুতরাং) কম — "
                   "যুক্তির ধারা বোঝা কঠিন হতে পারে।")
    return out
