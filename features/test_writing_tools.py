"""Offline writing-tools tests. Run: python3 features/test_writing_tools.py"""
import sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from features.writing_tools import (detect_tone, StyleGuide, Snippets,
                                    WritingAnalytics, citation,
                                    essay_check)

PASS = FAIL = 0
def check(name, cond):
    global PASS, FAIL
    print(("PASS " if cond else "FAIL ") + name)
    PASS, FAIL = PASS + bool(cond), FAIL + (not cond)

# Tone: labelled set, dominant must match
LABELLED = [
    ("মহোদয়, বিনীত নিবেদন এই যে অনুগ্রহপূর্বক ছুটি মঞ্জুর করবেন।", "formal"),
    ("Dear Sir, I hereby submit the report. Yours faithfully.", "formal"),
    ("আরে দোস্ত, কিরে, কী খবর?", "informal"),
    ("Hey yeah, that stuff is cool btw.", "informal"),
    ("দয়া করে ফাইলটি পাঠাবেন, ধন্যবাদ।", "polite"),
    ("Please send the file, thank you so much.", "polite"),
    ("তুই একটা বোকা, চুপ কর!", "rude"),
    ("That is stupid and useless nonsense.", "rude"),
    ("অভিনন্দন বন্ধু! ভালো থেকো, শুভেচ্ছা রইল।", "friendly"),
    ("Congratulations! Best wishes, take care.", "friendly"),
    ("জরুরি: অবিলম্বে রিপোর্ট পাঠান, আজকের মধ্যেই লাগবে।", "urgent"),
    ("Urgent: send it immediately, asap please.", "urgent"),
    ("অবশ্যই পারব, নিশ্চিতভাবে কোনো সন্দেহ নেই।", "confident"),
    ("I will definitely deliver, certainly.", "confident"),
    ("হয়তো হবে, ঠিক জানি না, হতে পারে।", "uncertain"),
    ("Maybe, perhaps, I am not sure.", "uncertain"),
    ("আজ আকাশ পরিষ্কার।", "neutral"),
    ("The meeting is at ten.", "neutral"),
]
correct = sum(detect_tone(t).dominant == want for t, want in LABELLED)
print(f"tone labelled accuracy {correct}/{len(LABELLED)}")
check("tone accuracy >= 85%", correct / len(LABELLED) >= 0.85)
check("tone summary bn", "আনুষ্ঠানিক" in detect_tone(LABELLED[0][0]).summary_bn())

sg = StyleGuide(); sg.add("utilize", "use"); sg.add("খুবই", "", "বাড়তি")
hits = sg.check("Please utilize this, খুবই ভালো।")
check("style guide hits", len(hits) == 2 and hits[0]["suggestions"] == ["use"])
with tempfile.TemporaryDirectory() as d:
    p = Path(d) / "sg.json"; sg.save(p)
    check("style guide roundtrip", len(StyleGuide.load(p).rules) == 2)

sn = Snippets(); sn.add("dhonnobad", "আপনার সহযোগিতার জন্য ধন্যবাদ।")
check("snippet expand", sn.expand("/dhonnobad").endswith("ধন্যবাদ।"))
check("snippet in text", "ধন্যবাদ" in sn.expand_in_text("শেষে /dhonnobad লিখলাম"))
check("snippet unknown kept", sn.expand_in_text("/unknown") == "/unknown")

class I: kind = "spelling"
an = WritingAnalytics()
an.record("এক দুই তিন চার পাঁচ ছয় সাত আট নয় দশ", [I()], "2026-12-22")
an.record("hello world", [], "2026-12-22")
s = an.summary()
check("analytics", s["checks"] == 2 and s["words"] == 12
      and s["top_kinds"] == [("spelling", 1)])

check("citation apa book",
      citation("apa", "book", "Rabindranath Tagore", "Gitanjali",
               year="1910", publisher="Macmillan")
      == "Tagore, R. (1910). Gitanjali. Macmillan.")
check("citation mla journal", "vol. 5" in citation(
    "mla", "journal", "Jane Smith", "On Writing", year="2020",
    journal="Writing Journal", volume="5", pages="10-20"))
check("citation chicago web", citation(
    "chicago", "web", "Jane Smith", "Page", url="https://x.y")
    .endswith("https://x.y."))

essay = ("ভূমিকা: এই রচনায় শিক্ষা নিয়ে আলোচনা করা হবে।\n\n"
         "প্রথমত শিক্ষা মানুষকে সচেতন করে। তবে সুযোগ সবার সমান নয়।\n\n"
         "উপসংহারে বলা যায় শিক্ষাই জাতির মেরুদণ্ড।")
e = essay_check(essay)
check("essay structure", e["paragraphs"] == 3 and e["has_intro_signal"]
      and e["has_conclusion_signal"] and e["transitions_found"])
check("essay warning", essay_check("শব্দ " * 200)["warnings_bn"])

# Selected-text seam (fake UIA pattern, no clipboard)
from features.uia_focus import _selected_from_pattern, read_selected_text
class _Range:
    def GetText(self, _n): return "নির্বাচিত লেখা"
class _Pattern:
    def GetSelection(self): return [_Range()]
class _Empty:
    def GetSelection(self): return []
check("selected text seam", _selected_from_pattern(_Pattern()) == "নির্বাচিত লেখা")
check("selected empty none", _selected_from_pattern(_Empty()) is None)
check("selected non-windows none", read_selected_text() is None)

print(f"\n{PASS} pass, {FAIL} fail")
sys.exit(1 if FAIL else 0)
