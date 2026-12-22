"""Hindi offline + locale packs + idle watcher tests.

Run: python features/test_languages.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from features.bn_check import get_checker  # noqa: E402
from features.idle_watcher import IdleWatcher  # noqa: E402
from features.languages import (LANGUAGES, default_packs,  # noqa: E402
                                pack_plan, resolve_packs)

FAIL = []


def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        FAIL.append(name)


c = get_checker()

# Hindi correct sentences: zero error-severity flags.
HI_CORRECT = [
    "मैं स्कूल जाता हूँ।", "लड़की किताब पढ़ती है।",
    "यह मेरी किताब है।", "वे लोग घर में हैं।", "आप कैसे हैं?",
    "धन्यवाद, आप बहुत अच्छे हैं।", "हिंदी भारत की भाषा है।",
    "हिन्दी भी सही वर्तनी है।", "मेरा घर दिल्ली में है।",
    "उसकी बहन डॉक्टर है।", "दो लड़के खेल रहे हैं।",
    "अच्छी किताब पढ़ो।", "मैं कल बाज़ार जाऊँगा।",
    "वह खाना खा रही है।", "हम सब दोस्त हैं।",
    "यह काम बहुत ज़रूरी है।", "पानी पी लो।", "समय पर आओ।",
    "उसमें कोई बात नहीं है।", "मुझे यह पसंद है।",
]
fp = [(t, [(i.word, i.suggestions) for i in c.check(t)
           if i.severity == "error"]) for t in HI_CORRECT]
fp = [x for x in fp if x[1]]
check(f"hindi correct FP error 0/{len(HI_CORRECT)} {fp}", not fp)

HI_ERRORS = [
    ("मैं स्कुल जाता हूँ।", "स्कूल"), ("यह कितब है।", "किताब"),
    ("लड़की स्कूल जाता है।", "जाती"),
    ("लड़का घर जाती है।", "जाता"),
    ("मेरा किताब कहाँ है?", "मेरी"), ("अच्छा लड़की है।", "अच्छी"),
    ("वे लोग घर में है।", "हैं"), ("मैं घर में हैं।", "हूँ"),
    ("वह घरमें है।", "घर में"), ("क्यूंकि वह आया।", "क्योंकि"),
    ("मुझे चाहिये।", "चाहिए"), ("दो लड़का खेल रहे हैं।", "लड़के"),
    ("पानि पी लो।", "पानी"), ("हिन्दि भाषा है।", "हिन्दी"),
    ("धन्यवाद् आपको।", "धन्यवाद"), ("समय् पर आओ।", "समय"),
]
catch = top = 0
for text, want in HI_ERRORS:
    hits = [i for i in c.check(text) if want in i.suggestions]
    catch += bool(hits)
    top += bool(hits and hits[0].suggestions[0] == want)
check(f"hindi catch {catch}/{len(HI_ERRORS)}", catch == len(HI_ERRORS))
check(f"hindi top1 {top}/{len(HI_ERRORS)}", top == len(HI_ERRORS))
check("hindi lazy-loaded only after Devanagari",
      c._hi is not None and c.hi.words)
check("urdu never flagged (no data bundled)",
      c.check("میں اسکول جاتا ہوں۔") == [])
check("bn/en unchanged smoke",
      any("যাব না" in i.suggestions
          for i in c.check("আমি স্কুলে যাবোনা।"))
      and any("receive" in i.suggestions
              for i in c.check("I recieve teh book.")))
check("bn split negation",
      any("ধরেনি" in i.suggestions for i in c.check(
          "সে ফোন ধরে নি।")))
check("en modal participle + since + redundancy",
      any("be held" in i.suggestions for i in c.check(
          "The meeting will held on Monday."))
      and any("has been suffering" in i.suggestions
              for i in c.check(
                  "He is suffering from fever since Monday."))
      and any(i.kind == "wordiness" for i in c.check(
          "The train arrives at 9 pm in the evening.")))

# Locale-based default packs (owner rule).
check("Bangladesh bn+en", default_packs("bn_BD") == ["bn", "en"])
check("France fr+en, no Bengali",
      default_packs("fr_FR") == ["fr", "en"]
      and default_packs("en_FR") == ["fr", "en"])
check("India hi+en, Tamil locale ta+en",
      default_packs("hi_IN") == ["hi", "en"]
      and default_packs("ta_IN") == ["ta", "en"])
check("Pakistan ur+en, Egypt ar+en, US en",
      default_packs("ur_PK") == ["ur", "en"]
      and default_packs("ar_EG") == ["ar", "en"]
      and default_packs("en_US") == ["en"])
check("manual choice wins",
      resolve_packs("fr_FR", ["bn", "en", "hi"])
      == ["bn", "en", "hi"])
check("registry tiers + sizes honest",
      LANGUAGES["bn"].tier == 1 and LANGUAGES["hi"].bundled
      and not LANGUAGES["ur"].bundled
      and LANGUAGES["fr"].tier == 2
      and pack_plan("fr_FR")["download_mb"] > 0
      and pack_plan("bn_BD")["download_mb"] == 0)

# Idle watcher: sleep ~nothing, wake on intent, unload on idle.
class FakeTimer:
    def __init__(self, delay, fn):
        self.delay, self.fn, self.cancelled = delay, fn, False
        self.daemon = False
    def start(self):
        pass
    def cancel(self):
        self.cancelled = True

now = [1000.0]
loads = []
w = IdleWatcher(lambda: loads.append(1) or {"engine": 1},
                idle_timeout_s=300,
                clock=lambda: now[0],
                timer_factory=FakeTimer)
check("asleep at start, no load", not w.awake and not loads)
check("non-wake event does not load",
      w.notify("mouse_move") is None and not loads)
eng = w.notify("focus_editable")
check("focus editable wakes + loads once",
      eng is not None and w.awake and len(loads) == 1)
w.notify("typing")
check("typing reuses engine", len(loads) == 1)
now[0] += 301
w._on_idle()
check("idle timeout unloads", not w.awake and w.sleep_count == 1)
w.notify("dictation_hotkey")
check("hotkey wakes again", w.awake and len(loads) == 2)
w.sleep_now()
check("sleep_now unloads", not w.awake)
check("memory measure returns int", isinstance(
    w.memory_bytes(), int))

# RAM optimize (owner rule): active bn+en must stay compact and
# Hindi must not load for bn/en-only text. Structural checks +
# a generous traced-memory bound in a fresh subprocess (measured
# ~28 MB traced after load + typo checks, 2026-12-22; the old
# dict indexes + eager Hindi load measured ~117 MB).
from features.bn_check import BnEnChecker  # noqa: E402

small = BnEnChecker(bn_words={"আমি", "স্কুলে", "যাব"},
                    en_words={"school", "big"})
small.check("আমি স্কুলে যাব। Teh schol is big.")
check("hindi not loaded for bn/en text", small._hi is None
      and not small._hi_tried)
c.bn.suggest("স্কুলx")
c.en.suggest("schol")
check("suggest indexes packed (not dict)",
      type(c.bn._deletion_index).__name__ == "_PackedIndex"
      and type(c.en._deletion_index).__name__ == "_PackedIndex"
      and type(c.bn._phonetic_index).__name__ == "_PackedIndex")
_flag_sets = [f for f in c.bn.flags.values() if f]
check("affix flag sets interned",
      len({id(f) for f in _flag_sets}) < len(_flag_sets) // 10)
check("words view shares flags keys",
      len(c.bn.words) == len(c.bn.flags)
      and "স্কুল" in c.bn.words)

import subprocess  # noqa: E402

_ram_script = (
    "import tracemalloc; tracemalloc.start();"
    "from features.bn_check import get_checker;"
    "c = get_checker();"
    "c.check('আমি স্কুলে যাবো। Teh schol is big.');"
    "c.check('সে বই পড়ছে। She recieved the mesage.');"
    "assert c._hi is None, 'hindi loaded for bn/en text';"
    "print(tracemalloc.get_traced_memory()[0])"
)
_ram = subprocess.run(
    [sys.executable, "-c", _ram_script],
    capture_output=True, text=True,
    cwd=str(Path(__file__).resolve().parent.parent))
_ram_mb = int(_ram.stdout.strip() or 0) / 1e6
check(f"active bn+en traced RAM {_ram_mb:.1f} MB < 45 MB",
      _ram.returncode == 0 and 0 < _ram_mb < 45)

print("ALL PASS" if not FAIL else f"FAILURES: {FAIL}")
sys.exit(1 if FAIL else 0)
