"""Talkvia learning system — the offline engine learns, AI only teaches.

Owner design (2026-12-22): hard sentences may go to an external AI
(via the owner's light VPS gateway, no model on the server), but the
correction is then distilled into the offline engine so the same
class never needs the AI again. Learning also comes from the user:
accepting a suggestion proves it right; "এই বানান ঠিক আছে" proves
the word right. Both signals are free and human-verified.

Safety contract (owner robustness rule):
- Learned pairs only RE-RANK / supply suggestions on issues the
  checker already raised. They never create a new flag, so a wrong
  learned pair cannot spoil correct text or add false positives.
- A word the user marked correct suppresses spelling flags for it.
- Personal learning applies immediately on this machine only.
  Global rule packs carry only validated entries (repeated
  confirmation or owner approval) and must pass the benchmark gate
  before rollout (see docs/LEARNING-ARCHITECTURE.md).
- Privacy: only wrong->right word pairs + counts are stored,
  never the user's sentences.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

SOURCES = ("ai", "user-accept", "user-dictionary", "rule-pack")
PACK_FORMAT = "bolun-rule-pack"
PACK_VERSION = 1
# A pair is globally validated after this many independent
# confirmations, or immediately with owner approval.
VALIDATE_COUNT = 3


@dataclass
class LearnedEntry:
    wrong: str
    right: str            # "" means: wrong is actually correct
    lang: str = "bn"
    count: int = 1
    rejects: int = 0
    source: str = "ai"
    owner_approved: bool = False
    updated: float = field(default_factory=time.time)

    @property
    def validated(self) -> bool:
        return self.owner_approved or (
            self.count >= VALIDATE_COUNT and self.rejects < self.count)

    def to_dict(self) -> dict:
        return {"wrong": self.wrong, "right": self.right,
                "lang": self.lang, "count": self.count,
                "rejects": self.rejects, "source": self.source,
                "owner_approved": self.owner_approved,
                "updated": self.updated}

    @classmethod
    def from_dict(cls, d: dict) -> "LearnedEntry":
        return cls(wrong=str(d["wrong"]), right=str(d.get("right", "")),
                   lang=str(d.get("lang", "bn")),
                   count=int(d.get("count", 1)),
                   rejects=int(d.get("rejects", 0)),
                   source=str(d.get("source", "ai")),
                   owner_approved=bool(d.get("owner_approved", False)),
                   updated=float(d.get("updated", 0)))


def _key(wrong: str, lang: str) -> tuple[str, str]:
    return (lang, wrong.strip().lower())


class LearnedStore:
    """Local learned-corrections store (JSON file, atomic-ish save)."""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else None
        self.entries: dict[tuple[str, str], LearnedEntry] = {}
        if self.path and self.path.exists():
            self.load()

    # -- persistence -------------------------------------------------
    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            for d in data.get("entries", []):
                e = LearnedEntry.from_dict(d)
                self.entries[_key(e.wrong, e.lang)] = e
        except Exception:
            self.entries = {}   # corrupt store must never crash app

    def save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(
            {"format": "bolun-learned", "version": 1,
             "entries": [e.to_dict() for e in self.entries.values()]},
            ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    # -- learning signals --------------------------------------------
    def learn(self, wrong: str, right: str, lang: str = "bn",
              source: str = "ai", owner_approved: bool = False,
              save: bool = True) -> LearnedEntry | None:
        wrong, right = wrong.strip(), right.strip()
        if not wrong or wrong.lower() == right.lower():
            return None
        if source not in SOURCES:
            source = "ai"
        k = _key(wrong, lang)
        e = self.entries.get(k)
        if e and e.right.lower() == right.lower():
            e.count += 1
            e.updated = time.time()
            e.owner_approved = e.owner_approved or owner_approved
        elif e and e.count >= VALIDATE_COUNT and not owner_approved:
            # Conflicting new teaching must not overwrite a
            # validated pair; count it as a reject signal instead.
            e.rejects += 1
            e.updated = time.time()
        else:
            e = LearnedEntry(wrong, right, lang, 1, 0, source,
                             owner_approved)
            self.entries[k] = e
        if save:
            self.save()
        return e

    def record_accept(self, wrong: str, right: str,
                      lang: str = "bn") -> LearnedEntry | None:
        """User accepted a suggestion: human-verified teaching."""
        return self.learn(wrong, right, lang, source="user-accept")

    def record_reject(self, wrong: str, right: str,
                      lang: str = "bn") -> None:
        e = self.entries.get(_key(wrong, lang))
        if e and e.right.lower() == right.strip().lower():
            e.rejects += 1
            e.updated = time.time()
            if e.rejects >= 2 and not e.owner_approved:
                del self.entries[_key(wrong, lang)]
            self.save()

    def record_correct_word(self, word: str,
                            lang: str = "bn") -> LearnedEntry | None:
        """'এই বানান ঠিক আছে' — never flag this word again."""
        return self.learn(word, "", lang, source="user-dictionary")

    # -- use ----------------------------------------------------------
    def suggestion_for(self, word: str, lang: str = "bn") -> str | None:
        e = self.entries.get(_key(word, lang))
        if e and e.right and e.rejects < 2:
            return e.right
        return None

    def is_correct_word(self, word: str, lang: str = "bn") -> bool:
        e = self.entries.get(_key(word, lang))
        return bool(e and not e.right)

    def apply_to_issues(self, issues: list) -> list:
        """Inject learned suggestions into existing issues only.

        Never creates issues; suppresses spelling flags on words
        the user marked correct. Returns the (filtered) list.
        """
        out = []
        for issue in issues:
            if issue.kind == "spelling" and self.is_correct_word(
                    issue.word, issue.lang):
                continue
            sug = self.suggestion_for(issue.word, issue.lang)
            if sug and sug.lower() != issue.word.lower():
                issue.suggestions = [sug] + [
                    s for s in issue.suggestions
                    if s.lower() != sug.lower()]
                issue.confidence = max(
                    getattr(issue, "confidence", 0.0), 0.98)
            out.append(issue)
        return out

    # -- rule packs (global rollout) ---------------------------------
    def export_pack(self, only_validated: bool = True) -> dict:
        entries = [e.to_dict() for e in self.entries.values()
                   if e.validated or not only_validated]
        return {"format": PACK_FORMAT, "version": PACK_VERSION,
                "created": time.time(), "entries": entries}

    def import_pack(self, pack: dict) -> int:
        if pack.get("format") != PACK_FORMAT:
            raise ValueError("not a bolun rule pack")
        if int(pack.get("version", 0)) > PACK_VERSION:
            raise ValueError("rule pack version too new")
        n = 0
        for d in pack.get("entries", []):
            e = LearnedEntry.from_dict(d)
            if self.learn(e.wrong, e.right, e.lang,
                          source="rule-pack",
                          owner_approved=e.owner_approved,
                          save=False):
                n += 1
        self.save()
        return n


def issue_confidence(issue) -> float:
    """How sure the offline engine is about this issue (0..1).

    High confidence = handle offline. Low confidence = candidate
    for the online AI second opinion (only if the user enabled it).
    """
    if getattr(issue, "confidence", 0.0):
        return float(issue.confidence)
    if issue.severity == "info":
        return 0.5
    if issue.kind in ("repeated", "double-space", "punct-space",
                      "punct-nospace", "bracket", "capitalization",
                      "contraction", "article"):
        return 0.97
    if issue.kind == "spelling":
        if issue.severity == "warning":
            return 0.45        # unknown name/loanword territory
        return 0.9 if issue.suggestions else 0.55
    if issue.severity == "warning":
        return 0.6
    return 0.85


def needs_online(issues: list, threshold: float = 0.7) -> list:
    """Issues uncertain enough to justify an online AI look."""
    return [i for i in issues if issue_confidence(i) < threshold]
