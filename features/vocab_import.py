"""Vocabulary import -- teach the dictionary many words at once (feature #1).

One click scans files Mim already has (the live ShopMartify catalog
prices.json, a CSV, a plain-text list, a JSON file) and adds every
product / brand name to the dictionary (features/dictionary.py), so
names the engine has never seen stop being misheard.

INTEGRATION (for the coordinator -- this module does NOT wire itself in):
  Config fields needed (ui/config.py DEFAULTS):
    - ``dictionary_path`` / ``dictionary_enabled`` -- same as
      features/dictionary.py (the import writes into that store).
    - ``vocab_import_sources`` (list of str, default []): last-used
      import file paths, remembered so the Settings "Import" button
      can offer "Import again" with one click.
  main.py hook points:
    - Settings window: an "Import vocabulary" button calling
      ``import_from_prices_json(<path>)`` /
      ``import_from_csv / _text / _json`` and showing the returned
      summary (added / already_known / skipped / total). No hook in
      the dictation path itself -- import is a manual, one-click action.
    - Optional startup refresh (coordinator's call, NOT automatic):
      re-importing the live prices.json on start would silently grow
      the dictionary; keep it behind the Settings button unless Mim
      asks for auto-refresh.
  Note: prices.json is Mim's own live catalog file; this module only
  READS it (and the test fixture copy under features/fixtures/).
"""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

from .dictionary import Dictionary

# Words that are never vocabulary on their own (generic filler inside
# product titles / sentences). Brand/model tokens are kept.
STOPWORDS = {
    "a", "an", "the", "and", "or", "for", "with", "of", "to", "in",
    "on", "by", "at", "from", "new", "men", "women", "men's", "women's",
    "up", "per", "etc", "free", "pro", "max", "mini", "plus",
}
# Single generic tokens that add nothing as hotwords even though they
# appear in product titles. (Brand/model tokens are kept.)
GENERIC_TOKENS = {
    "smartwatch", "watch", "headphones", "earbuds", "speaker", "camera",
    "gun", "massager", "shaver", "trimmer", "clipper", "grinder", "scale",
    "keyboard", "mouse", "toothbrush", "oven", "fryer", "shoes", "sneakers",
}

# Mim's own site/brand -- not a product in prices.json, but the catalog
# IS ShopMartify's, so importing the catalog teaches the site name too.
SITE_WORDS = ["ShopMartify"]

_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9'’\-/\.]*")
_PUNCT_ONLY = re.compile(r"^[^A-Za-z0-9\u0980-\u09FF]+$")


def _clean_token(tok: str) -> str:
    """Strip surrounding punctuation/quotes; empty when nothing is left."""
    tok = tok.strip(" \t\"'“”‘’()[]{}<>«»,;:!?")
    tok = tok.rstrip(".")
    return tok


def _is_measurement(tok: str) -> bool:
    """True for spec/measurement tokens, not names: 1.43, 120+, 2kg/0.1g,
    0.015mm/Click, 1080P, 2000km, 10000RPM, 220V, 50M, 5.8Ghz."""
    if "/" in tok or ("." in tok and any(c.isdigit() for c in tok)):
        return True
    return bool(re.fullmatch(
        r"\d+(\.\d+)?(mm|cm|km|m|mah|v|w|g|kg|gb|tb|mp|p|rpm|hz|ghz|db)",
        tok, re.IGNORECASE))


def _is_candidate_token(tok: str) -> bool:
    """A token worth keeping as a dictionary word."""
    if not tok or len(tok) < 2:
        return False
    if _PUNCT_ONLY.match(tok):
        return False
    if tok.replace(".", "").replace(",", "").replace("/", "").isdigit():
        return False
    # Digit-led tokens are model codes only when short and not a
    # measurement ("4S", "70mai", "A810" stay; "10000RPM", "0.015mm"
    # go). Letter-led tokens with digits ("MHW-3BOMBER") always stay.
    if tok[0].isdigit() and (_is_measurement(tok) or len(tok) > 6):
        return False
    if tok.lower() in STOPWORDS:
        return False
    if not any(c.isalpha() or "\u0980" <= c <= "\u09FF" for c in tok):
        return False
    return True


def _is_model_like(tok: str) -> bool:
    """Short model token: digit+letter mix, or short all-caps code."""
    return bool(re.search(r"\d", tok)) or (
        tok.isupper() and 1 < len(tok) <= 5) or len(tok) <= 3


def _can_start_phrase(tok: str) -> bool:
    """True when *tok* can start a multi-word product/brand phrase.

    Must be at least 2 chars and start with a letter (usually a
    capital) — or be a digit-led brand like "70mai" (digits followed
    by 2+ letters). Bare numbers, measurements and single characters
    ("1", "107", "220V", "2.0") never start a phrase.
    """
    if len(tok) < 2 or _is_measurement(tok):
        return False
    if tok[0].isalpha():
        return tok[0].isupper() or _is_model_like(tok)
    return bool(re.match(r"^\d+[A-Za-z]{2,}", tok))


def extract_candidates(text: str) -> tuple[list[str], int]:
    """Extract candidate dictionary words from *text*.

    Returns (candidates, skipped): multi-word product/brand names are
    kept whole (brand + model, up to 3 tokens) AND their individual
    tokens are kept too. Pure numbers / punctuation are skipped and
    counted in ``skipped``. Order is first-seen, deduplicated
    case-insensitively (first casing wins).
    """
    candidates: list[str] = []
    seen: set[str] = set()
    skipped = 0

    def _add(word: str) -> None:
        word = word.strip()
        if not word:
            return
        k = word.lower()
        if k not in seen:
            seen.add(k)
            candidates.append(word)

    raw_tokens = _TOKEN_RE.findall(text or "")
    tokens: list[str] = []
    for raw in raw_tokens:
        tok = _clean_token(raw)
        if not tok:
            skipped += 1
            continue
        tokens.append(tok)

    # Multi-word phrases: a run starting at a capitalised / brand-like
    # token, extended while the next token is capitalised or model-like
    # (max 3 tokens: brand + model + variant, e.g. "70mai Dash Cam",
    # "TIMEMORE Chestnut S3", "HAYLOU Watch 4S").
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if _can_start_phrase(tok):
            phrase = [tok]
            j = i + 1
            while j < len(tokens) and len(phrase) < 3:
                nxt = tokens[j]
                if (not _is_measurement(nxt)
                        and (nxt[0].isupper() or _is_model_like(nxt))):
                    phrase.append(nxt)
                    j += 1
                else:
                    break
            if len(phrase) >= 2:
                _add(" ".join(phrase))
            i = j if j > i + 1 else i + 1
        else:
            i += 1

    # Individual tokens.
    for tok in tokens:
        if _is_candidate_token(tok):
            if tok.lower() in GENERIC_TOKENS:
                skipped += 1
                continue
            _add(tok)
        else:
            skipped += 1
    return candidates, skipped

def _collect(all_candidates: list[str], seen: dict[str, int],
             cands: list[str]) -> None:
    """Dedupe candidates case-insensitively (first-seen wins), except
    that a mixed-case spelling replaces an all-caps one: listing
    titles shout ("SOUNDPEATS") while the brand styling is mixed
    ("SoundPEATS"). ``seen`` maps lowercased word -> index in
    ``all_candidates``."""
    for c in cands:
        k = c.lower()
        if k in seen:
            existing = all_candidates[seen[k]]
            ex_l = [ch for ch in existing if ch.isalpha()]
            new_l = [ch for ch in c if ch.isalpha()]
            if (ex_l and all(ch.isupper() for ch in ex_l)
                    and new_l and any(ch.islower() for ch in new_l)):
                all_candidates[seen[k]] = c
            continue
        seen[k] = len(all_candidates)
        all_candidates.append(c)


def _import_candidates(candidates: list[str], skipped: int,
                       dictionary: Dictionary, source: str) -> dict:
    added = already_known = 0
    for word in candidates:
        if dictionary.add(word, source=source):
            added += 1
        else:
            already_known += 1
    return {"added": added, "already_known": already_known,
            "skipped": skipped, "total": len(candidates) + skipped}


def _dict_or_default(dictionary: Dictionary | None) -> Dictionary:
    return dictionary if dictionary is not None else Dictionary()


def import_from_prices_json(path: str | Path,
                            dictionary: Dictionary | None = None) -> dict:
    """Import product/brand names from a ShopMartify prices.json.

    The file is a dict with a ``products`` list, each with a ``name``
    (a plain list of products / names is also accepted). Returns
    {added, already_known, skipped, total}. The live catalog at the
    time of writing has 49 products.
    """
    dictionary = _dict_or_default(dictionary)
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        products = data.get("products", [])
    else:
        products = data
    source = "import:%s" % Path(path).name
    all_candidates: list[str] = []
    skipped = 0
    seen: dict[str, int] = {}
    for prod in products:
        name = prod.get("name") if isinstance(prod, dict) else str(prod)
        if not name:
            continue
        cands, skip = extract_candidates(str(name))
        skipped += skip
        _collect(all_candidates, seen, cands)
    # The catalog is ShopMartify's own -- teach the site name too.
    for word in SITE_WORDS:
        if word.lower() not in seen:
            seen[word.lower()] = len(all_candidates)
            all_candidates.append(word)
    return _import_candidates(all_candidates, skipped, dictionary, source)


def import_from_csv(path: str | Path, column: str | None = None,
                    dictionary: Dictionary | None = None) -> dict:
    """Import words from a CSV file.

    ``column``: header name to read; None reads every cell. Returns
    {added, already_known, skipped, total}.
    """
    dictionary = _dict_or_default(dictionary)
    source = "import:%s" % Path(path).name
    all_candidates: list[str] = []
    skipped = 0
    seen: dict[str, int] = {}
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames and column:
            cols = [column]
        elif reader.fieldnames:
            cols = list(reader.fieldnames)
        else:
            cols = []
        for row in reader:
            for col in cols:
                cands, skip = extract_candidates(str(row.get(col) or ""))
                skipped += skip
                _collect(all_candidates, seen, cands)
    return _import_candidates(all_candidates, skipped, dictionary, source)


def import_from_text(path: str | Path,
                     dictionary: Dictionary | None = None) -> dict:
    """Import words from a plain-text file (one product/name per line,
    or free prose). Whole short lines are kept as phrases as well as
    their tokens. Returns {added, already_known, skipped, total}.
    """
    dictionary = _dict_or_default(dictionary)
    source = "import:%s" % Path(path).name
    text = Path(path).read_text(encoding="utf-8")
    all_candidates: list[str] = []
    skipped = 0
    seen: dict[str, int] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        cands, skip = extract_candidates(line)
        skipped += skip
        _collect(all_candidates, seen, cands)
    return _import_candidates(all_candidates, skipped, dictionary, source)


def import_from_json(path: str | Path,
                     dictionary: Dictionary | None = None) -> dict:
    """Import words from a generic JSON file: every string value in the
    document (recursively) is mined for candidate words. Returns
    {added, already_known, skipped, total}.
    """
    dictionary = _dict_or_default(dictionary)
    source = "import:%s" % Path(path).name
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    strings: list[str] = []

    def _walk(node) -> None:
        if isinstance(node, str):
            strings.append(node)
        elif isinstance(node, dict):
            for v in node.values():
                _walk(v)
        elif isinstance(node, list):
            for v in node:
                _walk(v)

    _walk(data)
    all_candidates: list[str] = []
    skipped = 0
    seen: dict[str, int] = {}
    for s in strings:
        cands, skip = extract_candidates(s)
        skipped += skip
        _collect(all_candidates, seen, cands)
    return _import_candidates(all_candidates, skipped, dictionary, source)
