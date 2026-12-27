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
check("urdu unselected never flagged",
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
# a traced-memory bound in a fresh subprocess (measured
# ~17.8-18.1 MB traced after load + typo checks, 2026-12-23
# round 4 blob-packed _PackedFlags word list + crc32 hash
# index + packed phonetic vocab; ~23.4 MB before it, ~27.4 MB
# before round 3, ~117 MB originally). Idle unload must
# actually hand the memory back (measured drop ~9.6 MB in this
# script; the bound below keeps margin under that).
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
check("flags packed (not dict), lookup intact",
      type(c.bn.flags).__name__ == "_PackedFlags"
      and type(c.en.flags).__name__ == "_PackedFlags"
      and c.bn.flags.get("স্কুল") is not None
      and c.bn.flags.get("স্কুলx") is None
      and "school" in c.en.words
      and len(c.en.words | {"zzz"}) == len(c.en.words) + 1)
check("freq packed blob, lookup intact",
      not hasattr(c.bn.freq_rank, "_words")
      and c.bn.freq_rank.get("স্কুল", 99999) < 30000
      and c.en.freq_rank.get("school", 99999) < 30000
      and "school" in c.en.freq_rank
      and c.en.freq_rank.get("zzzqqq") is None
      and len(c.bn.freq_rank) >= 25000
      and len(set(c.en.freq_rank)) == len(c.en.freq_rank))
check("small id/rank arrays + packed deletion vocab",
      c.bn.flags._ids.typecode == "H"
      and c.en.flags._ids.typecode == "H"
      and c.bn.freq_rank._ranks.typecode == "H"
      and c.en._deletion_index.word_idx.typecode == "H"
      and c.bn._deletion_index.words is None
      and c.bn._phonetic_index.words is None)
check("flags words blob-packed, hash lookup intact",
      not hasattr(c.bn.flags, "_words")
      and not hasattr(c.en.flags, "_words")
      and isinstance(c.bn.flags._blob, bytes)
      and c.bn.flags._hashes.typecode == "I"
      and c.bn.flags._hash_idx.typecode == "I"
      and c.en.flags._hash_idx.typecode == "H"
      and list(c.en.flags) == sorted(c.en.flags)
      and dict(list(c.en.flags.items())[:50])
      == {w: c.en.flags[w] for w in list(c.en.flags)[:50]})

import subprocess  # noqa: E402

_ram_script = (
    "import gc, tracemalloc; tracemalloc.start();"
    "from features.bn_check import get_checker, unload_checker;"
    "c = get_checker();"
    "c.check('আমি স্কুলে যাবো। Teh schol is big.');"
    "c.check('সে বই পড়ছে। She recieved the mesage.');"
    "assert c._hi is None, 'hindi loaded for bn/en text';"
    "print(tracemalloc.get_traced_memory()[0]);"
    "del c; unload_checker(); gc.collect();"
    "print(tracemalloc.get_traced_memory()[0])"
)
_ram = subprocess.run(
    [sys.executable, "-c", _ram_script],
    capture_output=True, text=True,
    cwd=str(Path(__file__).resolve().parent.parent))
_ram_lines = _ram.stdout.strip().splitlines()
_ram_mb = int(_ram_lines[0]) / 1e6 if _ram_lines else 0
_idle_mb = int(_ram_lines[1]) / 1e6 if len(_ram_lines) > 1 else 0
check(f"active bn+en traced RAM {_ram_mb:.1f} MB < 22 MB",
      _ram.returncode == 0 and 0 < _ram_mb < 22)
check(f"idle unload frees RAM {_ram_mb:.1f} -> {_idle_mb:.1f} MB",
      _ram.returncode == 0 and _ram_mb - _idle_mb >= 6)
# RAM 37k: সাধু paradigm table + bn extra packed, lookup intact.
from features.bn_check import BN_SADHU_TO_CHOLITO as _sadhu, _norm_bn
check("sadhu table packed, lookup intact",
      type(_sadhu).__name__ == "_PackedMap" and len(_sadhu) > 30000
      and _sadhu.get(_norm_bn("করিয়া")) == _norm_bn("করে")
      and _norm_bn("করিয়া") in c.bn.extra
      and len(c.bn.extra) > 50000)
# RAM 37l: blob offsets delta-encoded, span/lookup intact.
# RAM 54u: flags/keys/map-value blobs front-coded (shared
# prefix + suffix, checkpoint every 16); decode must be exact.
_off = c.bn.flags._offsets
_bn_words = list(c.bn.flags)
check("delta offsets packed, front-code decode intact",
      type(_off).__name__ == "_DeltaOffsets"
      and len(_off) == len(c.bn.flags) + 1
      and _bn_words == sorted(_bn_words)
      and all(c.bn.flags._word_at(i) == _bn_words[i]
              for i in (0, 1, 15, 16, 17, 300, 1000, 40000,
                        len(_bn_words) - 1))
      and all(w in c.bn.flags for w in _bn_words[::997])
      and "zzqqxx" not in c.en.flags
      and _off[len(c.bn.flags)] == len(c.bn.flags._blob))
_sadhu_items = list(_sadhu.items())
check("sadhu front-coded keys/values exact",
      _sadhu_items == sorted(_sadhu_items)
      and all(_sadhu.get(k) == v
              for k, v in _sadhu_items[::997]))

# ---- Worldwide registry (owner: all languages) ----
from features.languages import (LANGUAGES as _L, registry_summary,
                                script_of, lang_of, tokens as _ltoks)
_sum = registry_summary()
check(f"registry 150+ languages {_sum}",
      _sum["total"] >= 150 and _sum["status"].get("pack", 0) >= 50
      and _sum["region"].get("asia", 0) >= 80
      and _sum["region"].get("europe", 0) >= 40
      and _sum["region"].get("africa", 0) >= 25
      and _sum["region"].get("americas", 0) >= 20
      and _sum["region"].get("oceania", 0) >= 15)
for _code in ("as", "mr", "te", "ta", "kn", "ml", "gu", "pa",
              "or", "sa", "mai", "sat", "ks", "sd", "doi", "mni",
              "brx", "kok", "ps", "bal", "skr", "hno", "brh",
              "scl", "khw", "thr", "tmg", "new", "dz", "tsj",
              "si", "dv", "ar", "fa", "tr", "ku", "ckb", "he",
              "hy", "ka", "zh", "ja", "ko", "mn", "bo", "ug",
              "id", "ms", "vi", "th", "lo", "km", "my", "tl",
              "jv", "su", "kk", "uz", "ky", "tg", "tk", "az",
              "es", "fr", "de", "pt", "it", "nl", "pl", "cs",
              "uk", "ru", "bg", "hr", "sr", "el", "hu", "ro",
              "sw", "am", "ha", "yo", "ig", "zu", "af", "qu",
              "gn", "ay", "nah", "chr", "iu", "mi", "sm", "to",
              "fj", "haw", "tpi"):
    assert _code in _L, _code
check("all named Asian+world languages in registry", True)
check("blocked/segmenter honest",
      _L["ur"].status == "pack" and _L["mn"].status == "blocked"
      and _L["he"].status == "blocked"
      and _L["zh"].status == "segmenter"
      and _L["ja"].status == "segmenter"
      and not _L["ur"].bundled)
from pathlib import Path as _P
_packdir = _P(__file__).resolve().parent / "data" / "packs"
_missing = [c for c, l in _L.items() if l.status == "pack"
            and not (_packdir / (l.dic_stem + ".dic.gz")).exists()]
check(f"pack data present for pack languages {_missing}",
      not _missing)
check("pack sizes light (<1 MB each)",
      all(l.size_mb < 1.0 for l in _L.values()
          if l.status == "pack"))
check("script routing",
      script_of("தமிழ்") == "tamil" and lang_of("தமிழ்") == "ta"
      and script_of("한국어") == "hangul"
      and script_of("Привет") == "cyrillic"
      and script_of("Ελληνικά") == "greek"
      and script_of("Հայերեն") == "armenian"
      and script_of("ქართული") == "georgian"
      and script_of("ไทย") == "thai"
      and script_of("ខ្មែរ") == "khmer"
      and script_of("မြန်မာ") == "myanmar"
      and script_of("中文") == "han"
      and script_of("日本語を") == "japanese"
      and script_of("עברית") == "hebrew"
      and script_of("ਪੰਜਾਬੀ") == "gurmukhi"
      and script_of("ગુજરાતી") == "gujarati"
      and script_of("ଓଡ଼ିଆ") == "odia"
      and script_of("සිංහල") == "sinhala"
      and script_of("བོད") == "tibetan")
check("locale Canada/Australia/Bhutan/Nepal/Pakistan",
      default_packs("en_CA") == ["en", "fr"]
      and default_packs("fr_CA") == ["fr", "en"]
      and default_packs("en_AU") == ["en"]
      and default_packs("dz_BT") == ["dz", "en"]
      and default_packs("ne_NP") == ["ne", "en"]
      and default_packs("ur_PK") == ["ur", "en"]
      and default_packs("en_NZ") == ["en", "mi"])

# Generic pack checking: unique script auto (Tamil), selected
# ambiguous (Spanish/Arabic/Marathi), unknown never flagged.
from features.bn_check import BnEnChecker as _BEC
_g = _BEC()
_ta = _g.pack_checker("ta")
check("tamil pack loads lazy", _ta is not None and len(_ta.words) > 1000)
_ta_word = sorted(w for w in _ta.words if len(w) >= 7)[100]
check("tamil correct word no error",
      not [i for i in _g.check(_ta_word) if i.severity == "error"])
_ta_typo = _ta_word[:3] + _ta_word[4:]
_ta_issues = _g.check(_ta_typo)
check("tamil typo warning with suggestion",
      any(i.lang == "ta" and i.severity == "warning"
          for i in _ta_issues) or _ta.known(_ta_typo))
check("chinese/japanese never flagged",
      _g.check("我学习中文") == [] and _g.check("日本語を勉強します") == [])
check("urdu/arabic unselected never flagged",
      _g.check("میں اسکول جاتا ہوں۔") == [])
_g.set_languages(["es", "en"])
check("spanish selected: hola mundo not error",
      not [i for i in _g.check("Hola mundo")
           if i.severity == "error" and i.word.lower() == "hola"])
_g.set_languages(["ar", "en"])
_ar = _g.pack_checker("ar")
_ar_word = sorted(w for w in _ar.words if len(w) >= 5)[50]
check("arabic selected correct word no error",
      not [i for i in _g.check(_ar_word) if i.severity == "error"])
_g.set_languages(["mr", "en"])
_mr = _g.pack_checker("mr")
_mr_only = [w for w in sorted(_mr.words)
            if len(w) >= 5 and _g.hi is not None
            and not _g.hi.known(w)][:1]
check("marathi selected word not hindi-flagged",
      not _mr_only or not [i for i in _g.check(_mr_only[0])
                           if i.severity == "error"])
_g2 = _BEC()
_g2.check("আমি স্কুলে যাব। Hello world.")
check("no pack loaded for bn/en text", not _g2._packs)


# ---- Language pack batch 2 (2026-12-22): 22 new packs ----
# Debian (ml/tl/kk/uz/dz), LibreOffice (ckb), wooorm (hy/ka/
# tk/mk/ga/cy/lb/fo/fy/fur/ia/la), GNU Aspell (ms/az/mi/am).
# Licence text verified inside each upstream package; generic
# packs warning-only. Per pack: sampled dictionary words must
# not red-flag, deletion typos must warn with a suggestion.
import unicodedata as _ud
_BATCH2 = ["ml", "ms", "tl", "kk", "uz", "hy", "ka", "tk",
           "az", "mi", "am", "ckb", "dz", "mk", "ga", "cy",
           "lb", "fo", "fy", "fur", "ia", "la"]
check("batch2 all pack status",
      all(_L[code].status == "pack" for code in _BATCH2)
      and _sum["status"].get("pack", 0) >= 79)
for _code in _BATCH2:
    c.set_languages([_code, "en"])
    _chk = c.pack_checker(_code)
    _minlen = 3 if _code == "dz" else 5
    _words = sorted(
        w for w in _chk.words if len(w) >= _minlen and all(
            ch.isalpha() or _ud.category(ch).startswith("M")
            for ch in w))
    _step = max(1, len(_words) // 30)
    _sample = _words[::_step][:30]
    _fp = [w for w in _sample
           if [i for i in c.check(w) if i.severity == "error"]]
    check(f"batch2 {_code} correct FP error 0/{len(_sample)}",
          not _fp)
    _caught = _n = 0
    for _w in [w for w in _sample
               if len(w) >= (4 if _code == "dz" else 6)][:15]:
        _typo = _w[:len(_w) // 2] + _w[len(_w) // 2 + 1:]
        if _chk.known(_typo):
            continue
        _n += 1
        _hits = [i for i in c.check(_typo) if i.word == _typo
                 and i.severity == "warning" and i.suggestions]
        _caught += bool(_hits)
    check(f"batch2 {_code} typo warning {_caught}/{_n}",
          _n == 0 or _caught >= max(1, int(_n * 0.8)))
c.set_languages([])
c.set_languages(["az", "en"])
check("batch2 az correct word no error",
      not [i for i in c.check("şəxsiyyətinin")
           if i.severity == "error"])
c.set_languages([])

# ---- Language pack batch 3 (2026-12-22): 28 new packs ----
# Wiktionary CC BY-SA wordlists via kaikki.org (ur/or/sa/ps/km/
# my/jv/zu/ha/yo/qu/sd/ks/dv/su/ceb), GNU Aspell (fi/mt/yi/grc/
# wa/gv/csb/hsb), wooorm (hyw/ie/ltg/nds). Licence verified in
# each upstream package / Wiktionary CC BY-SA 4.0. Urdu ships
# clean at last (hunspell-ur still not bundled); warning-only.
_BATCH3 = ["ur", "or", "sa", "ps", "km", "my", "jv", "zu",
           "ha", "yo", "qu", "sd", "ks", "dv", "su", "ceb",
           "fi", "mt", "yi", "grc", "hyw", "ie", "ltg", "nds",
           "wa", "gv", "csb", "hsb"]
check("batch3 all pack status",
      all(_L[code].status == "pack" for code in _BATCH3)
      and _sum["status"].get("pack", 0) >= 107)
for _code in _BATCH3:
    c.set_languages([_code, "en"])
    _chk = c.pack_checker(_code)
    _words = sorted(
        w for w in _chk.words if len(w) >= 5 and all(
            ch.isalpha() or _ud.category(ch).startswith("M")
            for ch in w))
    _step = max(1, len(_words) // 30)
    _sample = _words[::_step][:30]
    _fp = [w for w in _sample
           if [i for i in c.check(w) if i.severity == "error"]]
    check(f"batch3 {_code} correct FP error 0/{len(_sample)}",
          not _fp)
    _caught = _n = 0
    for _w in [w for w in _sample if len(w) >= 6][:15]:
        _typo = _w[:len(_w) // 2] + _w[len(_w) // 2 + 1:]
        if _chk.known(_typo):
            continue
        _n += 1
        _hits = [i for i in c.check(_typo) if i.word == _typo
                 and i.severity == "warning" and i.suggestions]
        _caught += bool(_hits)
    check(f"batch3 {_code} typo warning {_caught}/{_n}",
          _n == 0 or _caught >= max(1, int(_n * 0.8)))
c.set_languages(["ur", "en"])
check("batch3 urdu correct sentence no flag",
      c.check("میں اسکول جاتا ہوں") == [])
check("batch3 urdu typo warning with fix",
      any(i.severity == "warning" and "جاتا" in i.suggestions
          for i in c.check("میں اسکول جتا ہوں")))
c.set_languages(["yo", "en"])
check("batch3 yoruba underdot word no error",
      not [i for i in c.check("iṣẹkulumọ")
           if i.severity == "error"])
# ---- Language pack batch 4 (2026-12-23): mai/ig + 6 ----
# Maithili/Igbo have no kaikki per-language file, no Aspell/
# wooorm/Debian pack (checked 2026-12-23); clean source is
# Wiktionary CC BY-SA 4.0 (en.wiktionary lemmas; Igbo also
# ig.wiktionary titles) — mai is a thin 162-word starter.
# xh/kok/sat/ss/sn/st via kaikki.org wiktextract CC BY-SA 4.0.
_BATCH4 = ["mai", "ig", "xh", "kok", "sat", "ss", "sn", "st"]
check("batch4 all pack status",
      all(_L[code].status == "pack" for code in _BATCH4)
      and _sum["status"].get("pack", 0) >= 115)
for _code in _BATCH4:
    c.set_languages([_code, "en"])
    _chk = c.pack_checker(_code)
    _words = sorted(
        w for w in _chk.words if len(w) >= 5 and all(
            ch.isalpha() or _ud.category(ch).startswith("M")
            for ch in w))
    _step = max(1, len(_words) // 30)
    _sample = _words[::_step][:30]
    _fp = [w for w in _sample
           if [i for i in c.check(w) if i.severity == "error"]]
    check(f"batch4 {_code} correct FP error 0/{len(_sample)}",
          not _fp)
    _caught = _n = 0
    for _w in [w for w in _sample if len(w) >= 6][:15]:
        _typo = _w[:len(_w) // 2] + _w[len(_w) // 2 + 1:]
        if _chk.known(_typo):
            continue
        _n += 1
        _hits = [i for i in c.check(_typo) if i.word == _typo
                 and i.severity == "warning" and i.suggestions]
        _caught += bool(_hits)
    check(f"batch4 {_code} typo warning {_caught}/{_n}",
          _n == 0 or _caught >= max(1, int(_n * 0.8)))
c.set_languages(["ig", "en"])
check("batch4 igbo dot-below word no error",
      not [i for i in c.check("abụọ agbọghọ")
           if i.severity == "error"])
c.set_languages(["mai", "en"])
check("batch4 maithili word no error",
      not [i for i in c.check("अहाँ")
           if i.severity == "error"])
c.set_languages([])
check("batch4 santali ol-chiki auto no error",
      not [i for i in c.check("ᱥᱟᱱᱛᱟᱲᱤ")
           if i.severity == "error"])
# Urdu grammar basics (2026-12-22): warning-only, accept-only,
# only when Urdu is selected; correct Urdu never flagged.
c.set_languages(["ur", "en"])
UR_ERRORS = [
    ("علی کا کتاب میز پر ہے", "کی"), ("یہ احمد کی گھر ہے", "کا"),
    ("اچھا لڑکی اسکول جاتی ہے", "اچھی"),
    ("لڑکی اسکول جاتا ہے", "جاتی"), ("فاطمہ گھر گیا", "گئی"),
    ("لڑکی کل اسکول جائے گا", "گی"),
    ("میں کھانا کھایا", "میں نے"), ("علی کتاب پڑھی", "علی نے"),
    ("میں نے اسکول گیا", "میں"), ("میں نے کھانا کھاتا ہوں", "میں"),
    ("لڑکا نے کھانا کھایا", "لڑکے"), ("دو لڑکا کھیل رہے ہیں", "لڑکے"),
    ("لڑکیاں نے کھانا کھایا", "لڑکیوں"),
    ("مجھے کو کتاب دو", "مجھے"), ("علی احمد کو بڑا ہے", "سے"),
    ("میں اسکول جاتا ہے", "ہوں"), ("ہم اسکول جاتا ہے", "جاتے ہیں"),
    ("لڑکے گھر میں ہے", "ہیں"), ("لڑکا گھر میں ہیں", "ہے"),
    ("اس نے کہا کی وہ آئے گا", "کہ"),
    ("علی کہ کتاب میز پر ہے", "کی"),
    ("مجھے پانی چاہئے", "چاہیے"),
    ("میز میں کتاب رکھی ہے", "پر"),
]
for _sent, _fix in UR_ERRORS:
    check(f"urdu grammar {_sent} -> {_fix}",
          any(i.kind == "grammar" and i.severity == "warning"
              and i.suggestions[:1] == [_fix]
              for i in c.check(_sent)))
UR_CORRECT = [
    "میں اسکول جاتا ہوں", "لڑکی اسکول جاتی ہے",
    "علی کا گھر بڑا ہے", "فاطمہ کی کتاب میز پر ہے",
    "میں نے کھانا کھایا", "میں نے کھانا کھا کر اسکول گیا",
    "اس نے کہا کہ وہ آئے گا", "یہ علی کی ہے",
    "میرے لیے پانی لاؤ", "استاد گھر میں ہیں",
    "کھانا لڑکی کھاتی ہے", "وہ کتاب پڑھتا ہے",
    "اس کی عمر زیادہ تھی", "عمر اسکول جاتا ہے",
    "ہم سب کا کام ہے", "وہ آہستہ آہستہ چلتا ہے",
    "لڑکے نے کھانا کھایا ہے", "علی کے گھر جاؤ",
    "ہم لڑکیاں اسکول جاتی ہیں", "آپ جاتی ہیں",
    "زمین میں بیج رکھا ہے", "کراچی پر حملہ ہوا",
    "شبیر اسکول جاتا ہے", "نامعلوم شخص گھر آیا",
]
for _sent in UR_CORRECT:
    check(f"urdu correct no flag: {_sent}",
          c.check(_sent) == [])
c.set_languages(["ar", "en"])
check("urdu grammar unselected never flagged",
      not [i for i in c.check("علی کا کتاب میز پر ہے")
           if i.kind == "grammar"])
# Arabic grammar basics (2026-12-22): warning-only, accept-only,
# only when Arabic is selected (and Urdu is not).
AR_ERRORS = [
    ("هذا سيارة جميلة", "هذه"), ("هذه كتاب جديد", "هذا"),
    ("الكتاب جميلة", "جميل"), ("السيارة جميل", "جميلة"),
    ("هو تذهب إلى المدرسة", "يذهب"), ("هي يذهب إلى المدرسة", "تذهب"),
    ("أنا يذهب إلى العمل", "أذهب"), ("هم يذهب إلى المدرسة", "يذهبون"),
    ("الولد كانت في البيت", "كان"), ("البنت كان في البيت", "كانت"),
    ("هو ليست هنا", "ليس"), ("الرجل التي جاء أمس", "الذي"),
    ("ذهبوا الطلاب إلى المدرسة", "ذهب"),
    ("الطلاب مجتهد", "مجتهدون"), ("الكتب جديد", "جديدة"),
    ("لم ذهب الولد إلى المدرسة", "يذهب"),
    ("لن يذهبون غدا", "يذهبوا"),
    ("ذهب الولد الى المدرسة", "إلى"), ("انا طالب", "أنا"),
    ("المدرسه كبيرة", "المدرسة"),
    ("الكتاب الطالب على الطاولة", "كتاب"),
    ("الولدان يذهب إلى المدرسة", "يذهبان"),
    ("ذهب في في الصباح", "في"),
    ("هذا الطلاب مجتهدون", "هؤلاء"),
]
for _sent, _fix in AR_ERRORS:
    check(f"arabic grammar {_sent} -> {_fix}",
          any(i.kind == "grammar" and i.severity == "warning"
              and i.suggestions[:1] == [_fix]
              for i in c.check(_sent)))
AR_CORRECT = [
    "هذا كتاب جديد", "هذه سيارة جميلة", "الكتاب جميل",
    "السيارة جميلة", "هو يذهب إلى المدرسة",
    "هي تذهب إلى المدرسة", "أنا أذهب إلى العمل",
    "هم يذهبون إلى المدرسة", "الولد كان في البيت",
    "البنت كانت في البيت", "هو ليس هنا", "هي ليست هنا",
    "الرجل الذي جاء أمس", "المرأة التي جاءت أمس",
    "ذهب الطلاب إلى المدرسة", "الطلاب مجتهدون",
    "الكتب جديدة", "لم يذهب الولد إلى المدرسة",
    "لن يذهبوا غدا", "ذهب الولد إلى المدرسة",
    "أنا طالب في الجامعة", "المدرسة كبيرة",
    "كتاب الطالب على الطاولة", "سيارة المعلم جديدة",
    "الولدان يذهبان إلى المدرسة", "ذهب في الصباح",
    "هؤلاء الطلاب مجتهدون", "كتابه على الطاولة",
    "مدرسته قريبة من البيت", "علي طالب مجتهد",
    "أنت تذهب إلى العمل", "أنت تذهبين إلى العمل",
    "حمزة طالب مجتهد", "جامعه قريب من البيت",
]
for _sent in AR_CORRECT:
    check(f"arabic correct no flag: {_sent}",
          c.check(_sent) == [])
c.set_languages(["ur", "en"])
check("arabic grammar unselected never flagged",
      not [i for i in c.check("هذا سيارة جميلة")
           if i.kind == "grammar"])
c.set_languages([])

# ---- Language pack batch 5 (2026-12-23): 26 new packs ----
# mag/mni/co/li/sc/nap/scn/tt/cv/sah/ilo/hil/ban/ace/tet/
# so/mg/ny/wo/ee/ak/ln/lus/eu/ky/tg, all Wiktionary
# CC BY-SA 4.0 via kaikki.org (eu/ky pruned to 70k shortest
# forms; wooorm Basque licence and Aspell Kyrgyz cwl decode
# remain unverified and unused). Warning-only like all packs.
_BATCH5 = ["mag", "mni", "co", "li", "sc", "nap", "scn", "tt",
           "cv", "sah", "ilo", "hil", "ban", "ace", "tet", "so",
           "mg", "ny", "wo", "ee", "ak", "ln", "lus", "eu",
           "ky", "tg"]
check("batch5 all pack status",
      all(_L[code].status == "pack" for code in _BATCH5)
      and _sum["status"].get("pack", 0) >= 141)
for _code in _BATCH5:
    c.set_languages([_code, "en"])
    _chk = c.pack_checker(_code)
    _words = sorted(
        w for w in _chk.words if len(w) >= 5 and all(
            ch.isalpha() or _ud.category(ch).startswith("M")
            for ch in w))
    _step = max(1, len(_words) // 30)
    _sample = _words[::_step][:30]
    _fp = [w for w in _sample
           if [i for i in c.check(w) if i.severity == "error"]]
    check(f"batch5 {_code} correct FP error 0/{len(_sample)}",
          not _fp)
    _caught = _n = 0
    for _w in [w for w in _sample if len(w) >= 6][:15]:
        _typo = _w[:len(_w) // 2] + _w[len(_w) // 2 + 1:]
        if _chk.known(_typo):
            continue
        _n += 1
        _hits = [i for i in c.check(_typo) if i.word == _typo
                 and i.severity == "warning" and i.suggestions]
        _caught += bool(_hits)
    check(f"batch5 {_code} typo warning {_caught}/{_n}",
          _n == 0 or _caught >= max(1, int(_n * 0.8)))
# IPA-letter / tone-mark orthography must not fragment-flag:
# Ewe ɛ/ɔ/ʋ + combining tone, Akan ɛ, Sicilian ḍ (core split
# "a" off and article-flagged it before the batch 5 fix).
for _code, _w in [("ee", "aʋatsotso"), ("ee", "núŋlɔ̀lá"),
                  ("ak", "mmerɛmmerɛ"), ("scn", "aḍḍumirà")]:
    c.set_languages([_code, "en"])
    check(f"batch5 {_code} {_w} no error",
          not [i for i in c.check(_w) if i.severity == "error"])
c.set_languages([])

# ---- Language pack batch 6 (2026-12-23): 30 new packs ----
# ast/ug/pi/io/ba/rm/krl/udm/myv/os/ce/av/tyv/za/shn/om/ti/
# bm/chr/iu/grt/haw/sm/to/fj/oj/dak/lkt/moh/cho, all
# Wiktionary CC BY-SA 4.0 via kaikki.org (ast/ug pruned to
# 70k shortest forms; pi Devanagari only). Warning-only.
_BATCH6 = ["ast", "ug", "pi", "io", "ba", "rm", "krl", "udm",
           "myv", "os", "ce", "av", "tyv", "za", "shn", "om",
           "ti", "bm", "chr", "iu", "grt", "haw", "sm", "to",
           "fj", "oj", "dak", "lkt", "moh", "cho"]
check("batch6 all pack status",
      all(_L[code].status == "pack" for code in _BATCH6)
      and _sum["status"].get("pack", 0) >= 171)
for _code in _BATCH6:
    c.set_languages([_code, "en"])
    _chk = c.pack_checker(_code)
    _words = sorted(
        w for w in _chk.words if len(w) >= 5 and all(
            ch.isalpha() or _ud.category(ch).startswith("M")
            for ch in w))
    _step = max(1, len(_words) // 30)
    _sample = _words[::_step][:30]
    _fp = [w for w in _sample
           if [i for i in c.check(w) if i.severity == "error"]]
    check(f"batch6 {_code} correct FP error 0/{len(_sample)}",
          not _fp)
    _caught = _n = 0
    for _w in [w for w in _sample if len(w) >= 6][:15]:
        _typo = _w[:len(_w) // 2] + _w[len(_w) // 2 + 1:]
        if _chk.known(_typo):
            continue
        _n += 1
        _hits = [i for i in c.check(_typo) if i.word == _typo
                 and i.severity == "warning" and i.suggestions]
        _caught += bool(_hits)
    check(f"batch6 {_code} typo warning {_caught}/{_n}",
          _n == 0 or _caught >= max(1, int(_n * 0.8)))
c.set_languages([])

# Modifier letters / combining accents must not fragment:
# Hawaiian ʻokina, Mohawk ʼ, Chechen combining macron.
for _code, _w in [("haw", "hoʻolohe"), ("moh", "atókwaʼ"),
                  ("ce", "а̄нгалин"), ("av", "бу́кӀа")]:
    c.set_languages([_code, "en"])
    check(f"batch6 {_code} {_w} no error",
          not [i for i in c.check(_w) if i.severity == "error"])
c.set_languages([])

# ---- Language pack batch 7 (2026-12-23): 37 new packs ----
# wal/arn/ik/nv/mah/pon/chk via kaikki.org; ht/se/tpi/nr/yua/
# gez/bho/ve/ts/tcy/skr/rap/kg/tn/kab/hop/khw/pau/sid/ch/
# min/kha/bi/brh/hif/lg/na/ay/niu/jam from en.wiktionary
# CC BY-SA 4.0 lemma lists (thin starters). Warning-only.
_BATCH7 = ["wal", "arn", "ik", "nv", "mah", "pon", "chk", "ht",
           "se", "tpi", "nr", "yua", "gez", "bho", "ve", "ts",
           "tcy", "skr", "rap", "kg", "tn", "kab", "hop", "khw",
           "pau", "sid", "ch", "min", "kha", "bi", "brh", "hif",
           "lg", "na", "ay", "niu", "jam"]
check("batch7 all pack status",
      all(_L[code].status == "pack" for code in _BATCH7)
      and _sum["status"].get("pack", 0) >= 208)
for _code in _BATCH7:
    c.set_languages([_code, "en"])
    _chk = c.pack_checker(_code)
    _words = sorted(
        w for w in _chk.words if len(w) >= 5 and all(
            ch.isalpha() or _ud.category(ch).startswith("M")
            for ch in w))
    _step = max(1, len(_words) // 30)
    _sample = _words[::_step][:30]
    _fp = [w for w in _sample
           if [i for i in c.check(w) if i.severity == "error"]]
    check(f"batch7 {_code} correct FP error 0/{len(_sample)}",
          not _fp)
    _caught = _n = 0
    for _w in [w for w in _sample if len(w) >= 6][:15]:
        _typo = _w[:len(_w) // 2] + _w[len(_w) // 2 + 1:]
        if _chk.known(_typo):
            continue
        _n += 1
        _hits = [i for i in c.check(_typo) if i.word == _typo
                 and i.severity == "warning" and i.suggestions]
        _caught += bool(_hits)
    check(f"batch7 {_code} typo warning {_caught}/{_n}",
          _n == 0 or _caught >= max(1, int(_n * 0.8)))
# Modifier-letter glottal stop must not leave a bogus English
# contraction flag on the tail fragment (ixiʼim -> "im").
c.set_languages(["yua", "en"])
check("batch7 yua ixiʼim no error",
      not [i for i in c.check("ixiʼim") if i.severity == "error"])
c.set_languages([])

# ---- Language pack batch 8 (2026-12-23): 6 new packs ----
# vec/kbd/rw/gn/nah/zgh from native Wiktionary editions
# (title lists, CC BY-SA 4.0 rightsinfo verified per edition;
# script-filtered, hyphenated compounds excluded).
_BATCH8 = ["vec", "kbd", "rw", "gn", "nah", "zgh"]
check("batch8 all pack status",
      all(_L[code].status == "pack" for code in _BATCH8)
      and _sum["status"].get("pack", 0) >= 214
      and _sum["status"].get("planned", 99) <= 47)
for _code in _BATCH8:
    c.set_languages([_code, "en"])
    _chk = c.pack_checker(_code)
    check(f"batch8 {_code} pack loads",
          _chk is not None and len(_chk.words) >= 300)
    _words = sorted(
        w for w in _chk.words if len(w) >= 5 and all(
            ch.isalpha() or _ud.category(ch).startswith("M")
            for ch in w))
    _step = max(1, len(_words) // 30)
    _sample = _words[::_step][:30]
    _fp = [w for w in _sample
           if [i for i in c.check(w) if i.severity == "error"]]
    check(f"batch8 {_code} correct FP error 0/{len(_sample)}",
          not _fp)
    _caught = _n = 0
    for _w in [w for w in _sample if len(w) >= 6][:15]:
        _typo = _w[:len(_w) // 2] + _w[len(_w) // 2 + 1:]
        if _chk.known(_typo):
            continue
        _n += 1
        _hits = [i for i in c.check(_typo) if i.word == _typo
                 and i.severity == "warning" and i.suggestions]
        _caught += bool(_hits)
    check(f"batch8 {_code} typo warning {_caught}/{_n}",
          _n == 0 or _caught >= max(1, int(_n * 0.8)))
c.set_languages([])

print("ALL PASS" if not FAIL else f"FAILURES: {FAIL}")
sys.exit(1 if FAIL else 0)
