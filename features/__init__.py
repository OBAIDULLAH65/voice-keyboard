"""Voice-keyboard extra features (approved 2026-11-28): vocabulary
import (#1), spelling alphabet (#8), and the shared dictionary store
(also used by feature #4 Dictionary Auto-Learn).
Pure stdlib — no Qt, no torch.
"""
from .dictionary import Dictionary
from .spelling import parse_spelling, spell_and_learn
from .vocab_import import (extract_candidates, import_from_csv,
                           import_from_json, import_from_prices_json,
                           import_from_text)

__all__ = [
    "Dictionary", "parse_spelling", "spell_and_learn",
    "extract_candidates", "import_from_csv", "import_from_json",
    "import_from_prices_json", "import_from_text",
]
