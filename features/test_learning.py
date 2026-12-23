"""Learning system + online routing + language registry tests.
Run: python features/test_learning.py"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from features.bn_check import BnEnChecker, Issue, get_checker
from features.languages import LANGUAGES, lang_of, script_of, tokens
from features.learning import (LearnedStore, issue_confidence,
                               needs_online)
from features.online_check import (GatewayProvider, NullProvider,
                                   OnlineConfig, OnlineSuggestion,
                                   get_provider, learn_from_online)

PASS = []


def check(name, cond):
    PASS.append(cond)
    print(("PASS" if cond else "FAIL"), name)


# --- learning store -------------------------------------------------
with tempfile.TemporaryDirectory() as td:
    path = Path(td) / "learned.json"
    store = LearnedStore(path)
    store.learn("যাইতেছে", "যাচ্ছে", "bn", source="ai")
    check("learn+suggest", store.suggestion_for("যাইতেছে", "bn") == "যাচ্ছে")
    check("persisted", LearnedStore(path).suggestion_for(
        "যাইতেছে", "bn") == "যাচ্ছে")
    store.record_accept("যাইতেছে", "যাচ্ছে", "bn")
    store.record_accept("যাইতেছে", "যাচ্ছে", "bn")
    e = store.entries[("bn", "যাইতেছে")]
    check("validated after repeats", e.validated and e.count == 3)
    store.learn("যাইতেছে", "যায়", "bn", source="ai")
    check("conflict cannot overwrite validated",
          store.suggestion_for("যাইতেছে", "bn") == "যাচ্ছে")
    store.record_correct_word("স্মার্টওয়াচ", "bn")
    check("correct word", store.is_correct_word("স্মার্টওয়াচ", "bn"))
    pack = store.export_pack()
    check("pack only validated",
          pack["format"] == "bolun-rule-pack"
          and all(x["wrong"] != "স্মার্টওয়াচ" for x in pack["entries"]))
    store2 = LearnedStore()
    n = store2.import_pack(pack)
    check("pack import", n >= 1
          and store2.suggestion_for("যাইতেছে", "bn") == "যাচ্ছে")
    try:
        store2.import_pack({"format": "nope", "entries": []})
        check("bad pack rejected", False)
    except ValueError:
        check("bad pack rejected", True)
    store.record_reject("যাইতেছে", "যাচ্ছে", "bn")
    store.record_reject("যাইতেছে", "যাচ্ছে", "bn")
    check("rejects drop unapproved pair",
          store.suggestion_for("যাইতেছে", "bn") is None)

# --- apply to issues: re-rank only, never create flags --------------
store = LearnedStore()
store.learn("recieve", "receive", "en", source="user-accept")
store.record_correct_word("Bolun", "en")
issues = [Issue(0, 7, "recieve", "spelling", "en", ["relieve"]),
          Issue(8, 13, "Bolun", "spelling", "en", ["Bolus"])]
out = store.apply_to_issues(issues)
check("learned suggestion first", out[0].suggestions[0] == "receive")
check("correct word unflagged", len(out) == 1)
check("no new flags from learning",
      store.apply_to_issues([]) == [])

# --- integration with real checker ----------------------------------
checker = get_checker()
base = checker.check("আমি স্কুলে যাইতেছে")
store = LearnedStore()
store.learn("যাইতেছে", "যাচ্ছে", "bn", source="ai")
checker.learned = store
with_learned = checker.check("আমি স্কুলে যাইতেছে")
checker.learned = None
check("checker uses learned suggestion",
      any(i.suggestions[:1] == ["যাচ্ছে"] for i in with_learned))
check("issue count unchanged by learning",
      len(with_learned) == len(base))
clean = "আমি স্কুলে যাচ্ছি।"
check("correct text still clean",
      [i for i in checker.check(clean) if i.severity == "error"] == [])

# --- confidence routing ---------------------------------------------
warn = Issue(0, 4, "নামটা", "spelling", "bn", [], severity="warning")
err = Issue(0, 7, "recieve", "spelling", "en", ["receive"])
rep = Issue(0, 9, "the the", "repeated", "en", ["the"])
check("confidence order",
      issue_confidence(rep) > issue_confidence(err)
      > issue_confidence(warn))
check("needs_online picks uncertain only",
      needs_online([warn, err, rep]) == [warn])

# --- online client: default off, fallback, gateway shape ------------
check("default off = null provider",
      isinstance(get_provider(OnlineConfig()), NullProvider))
check("enabled without key = null",
      isinstance(get_provider(OnlineConfig(
          enabled=True, gateway_url="https://x")), NullProvider))


class FakeResp:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return (b'{"suggestions":[{"wrong":"\\u09af\\u09be\\u0987'
                b'\\u09a4\\u09c7\\u099b\\u09c7","right":"\\u09af'
                b'\\u09be\\u099a\\u09cd\\u099b\\u09c7","lang":"bn"}]}')


cfg = OnlineConfig(enabled=True, gateway_url="https://gw.example/v1",
                   api_key="test-key")
prov = GatewayProvider(cfg, opener=lambda req, timeout: FakeResp())
sugs = prov.check_sentence("আমি যাইতেছে", "bn")
check("gateway reply parsed",
      len(sugs) == 1 and sugs[0].right == "যাচ্ছে")


def boom(req, timeout):
    raise OSError("offline")


check("network failure = silent fallback",
      GatewayProvider(cfg, opener=boom).check_sentence("x", "bn") == [])
store = LearnedStore()
check("learn from online",
      learn_from_online(store, sugs) == 1
      and store.suggestion_for("যাইতেছে", "bn") == "যাচ্ছে")

# --- language registry / script routing -----------------------------
check("registry bn/en/hi/ur",
      {"bn", "en", "hi", "ur", "ar", "fr", "es"} <= set(LANGUAGES)
      and LANGUAGES["ur"].rtl and LANGUAGES["hi"].bundled
      and not LANGUAGES["ur"].bundled)
check("script detect",
      script_of("বাংলা") == "bengali"
      and script_of("हिन्दी") == "devanagari"
      and script_of("اردو") == "arabic"
      and script_of("hello") == "latin")
check("lang routing",
      lang_of("हिन्दी") == "hi" and lang_of("اردو") == "ur"
      and lang_of("বাংলা") == "bn" and lang_of("hello") == "en")
toks = tokens("আমি हिन्दी اردو hello")
check("mixed tokens", [t[3] for t in toks] == ["bn", "hi", "ur", "en"])

print(f"\n{sum(PASS)}/{len(PASS)} passed")
sys.exit(0 if all(PASS) else 1)
