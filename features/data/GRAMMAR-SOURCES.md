# Bengali grammar sources used for bn_check rules

Added 2026-12-21 at the owner's request: learn from Bengali
grammar books and add that knowledge to the checker.

## Copyright approach

No book text, PDFs, or example sentences were copied into this
repo. Grammar rules and facts are not copyrightable; every rule
below was implemented in our own code with our own Bengali
explanations and our own test sentences. Sources were read for
the rules only.

## Sources read

| Source | What it is | License status | How used |
|---|---|---|---|
| ণত্ব বিধান ও ষত্ব বিধান, Bengali Wikipedia | ণত্ব/ষত্ব rule summary | CC BY-SA (Wikipedia) | Rule facts: ঋ/র/ষ-এর পর ণ, ট-বর্গের আগে ণ/ষ, বাধক বর্ণ, ব্যতিক্রম |
| বাংলা শব্দতত্ত্ব — রবীন্দ্রনাথ ঠাকুর, Bengali Wikisource | Classic Bengali linguistics book (author died 1941) | Public domain in Bangladesh (life+60) | শব্দদ্বৈত (reduplication) background; confirms সঙ্গে সঙ্গে-জাতীয় রূপ শুদ্ধ |
| প্রমিত বাংলা বানানের নিয়ম (Bangla Academy standard spelling rules, summaries) | Official standard spelling rules | Rules/facts; academy text not copied | অ-তৎসম শব্দে ই/উ, রেফের পর দ্বিত্ব নয়, শেষে বিসর্গ নয়, কি/কী, অ্যা, ইন্-প্রত্যয়ে ঈ→ি, ঈদ/ইদ দুটোই প্রচলিত |
| বাংলা ব্যাকরণ ও নির্মিতি (NCTB, class 9–10) — chapter/topic list | School grammar textbook syllabus | Copyrighted textbook; only the topic list was consulted, nothing copied | Which grammar topics exist (সন্ধি, সমাস, উপসর্গ, প্রত্যয়, কারক, বচন...) to prioritise implementable rules |
| সন্ধি (ব্যঞ্জন/বিসর্গ) rule summaries | Sandhi rule references | Rules/facts only | বিসর্গসন্ধি রূপ: নিষ্কাম, দুষ্কর, নীরব, মনোযোগ; দুঃ উপসর্গে হ্রস্ব উ |

Modern grammar books by living/recent authors (e.g. university
ব্যাকরণ texts) were NOT copied or bundled; only the underlying
traditional rules — which long predate any modern book — were
implemented.

## Rules implemented from these sources

In `features/bn_check.py` (`_grammar_word_fix` + tables):

- **ণত্ব বিধান**: ট-বর্গের আগে ন→ণ (ঘন্টা→ঘণ্টা); ঋ/র/ষ-এর পর
  ন→ণ, মাঝে বাধক বর্ণ (চ-বর্গ, ত-বর্গ, ল, শ, স) থাকলে নয়;
  ব্যতিক্রম তালিকা (দুর্নীতি, দর্শন, ঝরনা...). Only fires when
  the corrected form is a known dictionary word.
- **ষত্ব বিধান**: ট-বর্গের আগে স→ষ (পুস্টি→পুষ্টি); ঋ/ৃ-এর পর
  স→ষ (কৃসক→কৃষক); ই/উ-কারান্ত উপসর্গের পর স→ষ
  (অভিসেক→অভিষেক, নিসেধ→নিষেধ).
- **রেফের পর দ্বিত্ব নয়**: কার্য্য→কার্য, সূর্য্য→সূর্য, ধর্ম্ম→ধর্ম.
- **বিসর্গসন্ধি রূপ**: নিস্কাম→নিষ্কাম, দুস্কর→দুষ্কর,
  বহিস্কার→বহিষ্কার, নিরব→নীরব, মনযোগ→মনোযোগ.
- **দুঃ উপসর্গে হ্রস্ব উ**: দূরবস্থা→দুরবস্থা, দূর্নীতি→দুর্নীতি
  (দূরদর্শন/দূরত্ব অপরিবর্তিত).
- **শব্দের শেষে বিসর্গ নয়**: কার্যতঃ→কার্যত, মূলতঃ→মূলত.
- **ইন্-প্রত্যয়**: মন্ত্রীসভা→মন্ত্রিসভা, প্রাণীবিদ্যা→প্রাণিবিদ্যা,
  সহযোগীতা→সহযোগিতা.
- **প্রমিত ঈ→ই** (অ-তৎসম): সরকারী→সরকারি, লাইব্রেরী→লাইব্রেরি
  (warning-level, accept-only).
- **কি/কী**: হ্যাঁ-না প্রশ্নে কি (তুমি কী যাবে? → কি),
  সর্বনামে কী (কি করে → কী করে) — guarded, warning-level.
- **এ্যা নয়, অ্যা**: এ্যাকাউন্ট→অ্যাকাউন্ট.
- **ঙ/ং**: আকাংখা→আকাঙ্ক্ষা (ক্ষ-এর আগে ঙ).
- **যুক্তাক্ষর বাদ পড়া**: উচ্ছাস→উচ্ছ্বাস, দ্বন্দ→দ্বন্দ্ব,
  সান্তনা→সান্ত্বনা, ধংস→ধ্বংস.

## Not added, and why

- **কারক/বিভক্তি, বাচ্য, উক্তি, সমাস-বিশ্লেষণ**: need sentence
  parsing/context; rule-only versions would false-flag correct
  text. Needs the optional AI layer (owner decision, default off).
- **Full সন্ধি/সমাস generation**: only common wrong forms are
  corrected; generating every sandhi form is out of scope.
- **Book example sentences / exercise lists**: copyrighted
  expression, not copied. All test sentences are our own.
- **ঈদ vs ইদ**: both are in wide standard use; neither is
  flagged.

## Name/vocabulary teaching lists (2026-12-21, owner instruction)

`bn_extra.txt` gained curated name lists so correct names are
never flagged and misspellings suggest the correct name first:
flowers, fruits, birds, rivers, fish, trees, animals,
professions, foods/dishes, drinks, spices, vegetables, clothing,
vehicles, sports, household items, school subjects,
illness/medicine, technology, countries/cities, festivals,
colours, kinship and common place nouns (~1,050 new entries).
English-origin names are written in Bengali script as actually
used (অর্কিড, টিউলিপ, পিজ্জা, বার্গার, স্ট্রবেরি, পেঙ্গুইন).

Names themselves are facts, not copyrightable expression. Lists
were curated by us, cross-checked against Bengali Wikipedia
category/list pages (CC BY-SA 4.0), e.g. বাংলাদেশের নদ-নদীর
তালিকা. No article text or example sentences were copied.
Rare/obscure words were deliberately left out: every word added
as "known" can mask a real misspelling, so lists stay to names a
dictation user plausibly says.
