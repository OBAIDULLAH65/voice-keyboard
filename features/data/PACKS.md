# Language packs — attribution manifest (2026-12-22)

Core app bundles bn+en+hi only. Every pack below is a lazy
download (gzip .dic/.aff in features/data/packs/ in the repo,
served to the app on demand into models/). Packs were pruned
to at most 70,000 roots (affix-bearing + shortest/common
first) and converted to UTF-8; Turkish is wordlist-only
(upstream per-word flag lists are tens of MB) and Korean is
wordlist-only (upstream .aff is 11 MB). Batch 2 (2026-12-22,
22 packs) added Debian/GNU Aspell/wooorm sources after
verifying licence text inside each upstream package;
ms/tl/az/mi/am/uz/fy are wordlist-only (Aspell wordlists or
huge upstream .aff). Batch 3 (2026-12-22, 28 packs) added
Wiktionary CC BY-SA 4.0 wordlists via kaikki.org wiktextract
(ur/or/sa/ps/km/my/jv/zu/ha/yo/qu/sd/ks/dv/su/ceb — lemmas +
inflected forms, script-filtered, Arabic diacritics stripped;
several are thin starter lists, marked below), GNU Aspell
(fi/mt/yi/grc/wa/gv/csb/hsb, licence in Copyright+COPYING of
each tarball, prezip .cwl decoded) and wooorm (hyw/ie/ltg/nds,
licence file in package). Batch 4 (2026-12-23, 8 packs) added Maithili/Igbo from
Wiktionary CC BY-SA 4.0 lemma lists (en.wiktionary; Igbo
also ig.wiktionary titles — no kaikki per-language file,
Aspell, wooorm or Debian pack exists for mai/ig; Maithili
is a thin 162-word starter) and xh/kok/sat/ss/sn/st via
kaikki.org wiktextract CC BY-SA 4.0. Batch 5 (2026-12-23,
26 packs) added mag/mni/co/li/sc/nap/scn/tt/cv/sah/ilo/
hil/ban/ace/tet/so/mg/ny/wo/ee/ak/ln/lus/eu/ky/tg, all
Wiktionary CC BY-SA 4.0 via kaikki.org wiktextract
(lemmas + inflected forms, script-filtered; eu/ky pruned
to 70,000 shortest forms — this bypasses the unverified
wooorm Basque licence and the unverified Aspell Kyrgyz
cwl decode, neither of which was used; mag 77 and mni 440
are thin starters). No kaikki file exists for vec/se/min/
ht/gn/ay/nah/kha (checked 2026-12-23). Batch 6 (2026-12-23,
30 packs) added ast/ug/pi/io/ba/rm/krl/udm/myv/os/ce/av/
tyv/za/shn/om/ti/bm/chr/iu/grt/haw/sm/to/fj/oj/dak/lkt/
moh/cho, all Wiktionary CC BY-SA 4.0 via kaikki.org
wiktextract (ast/ug pruned to 70,000 shortest forms; pi
Devanagari forms only; several thin starters). No kaikki
file for doi/bho/tn/ts/ve/nr/lg/ff/kg/kab/fil/rw and most
remaining planned languages (checked 2026-12-23).
Batch 7 (2026-12-23, 37 packs) added wal/arn/ik/nv/mah/
pon/chk via kaikki.org wiktextract CC BY-SA 4.0 (these
kaikki files were missed in earlier checks) and ht/se/tpi/
nr/yua/gez/bho/ve/ts/tcy/skr/rap/kg/tn/kab/hop/khw/pau/
sid/ch/min/kha/bi/brh/hif/lg/na/ay/niu/jam from
en.wiktionary CC BY-SA 4.0 lemma lists (Category:<language>
lemmas via API; Jamaican Creole via POS categories — it has
no lemmas category). Lemma lists are thin starters (mostly
100–550 words; ht 1,986, se 4,018, tpi 1,602) — known words
are protected, unknown correct words warn only when the
language is selected, never error. Not shipped this round:
xsr (only 5 Devanagari lemmas), lif (80 words, but Limbu is
a unique script that auto-checks — an 80-word list would
warn on most correct Limbu text), brx (64) and awa (94),
all below the 100-word starter floor. Still no clean source
found for gn/nah/vec/rw/ff/fil and the other remaining
planned languages (no kaikki file, no en.wiktionary lemma
category — checked 2026-12-23). Batch 8 (2026-12-23,
6 packs) added vec/kbd/rw/gn/nah/zgh from their native
Wiktionary editions (vec/kbd/rw/gn/nah/zgh.wiktionary.org
title lists, CC BY-SA 4.0 verified via API rightsinfo on
each edition; single-token, script-filtered, hyphenated
compounds excluded; rw 311 and zgh 999 are thin starters).
Native-edition title lists include some foreign-language
entries, which only protect words, never flag correct text.
47 planned languages remain with no clean source found yet.
Pruning/thin lists
mean rare words become amber warnings, never red errors.

| ace | Acehnese | 592→592 | 0.002 | Wiktionary (Acehnese) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin |
| ak | Akan | 1,860→1,860 | 0.006 | Wiktionary (Akan) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| arn | Mapudungun | 3,794→3,794 | 0.01 | Wiktionary (Mapudungun) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| ast | Asturian | 82,647→70,000 | 0.175 | Wiktionary (Asturian) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, pruned to 70,000 shortest forms |
| av | Avar | 1,700→1,700 | 0.006 | Wiktionary (Avar) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin |
| ay | Aymara | 108→108 | 0.001 | Wiktionary (Aymara) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| ba | Bashkir | 19,757→19,757 | 0.059 | Wiktionary (Bashkir) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| ban | Balinese | 693→693 | 0.002 | Wiktionary (Balinese) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin |
| bho | Bhojpuri | 262→262 | 0.001 | Wiktionary (Bhojpuri) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| bi | Bislama | 176→176 | 0.001 | Wiktionary (Bislama) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| bm | Bambara | 734→734 | 0.002 | Wiktionary (Bambara) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin starter |
| brh | Brahui | 162→162 | 0.001 | Wiktionary (Brahui) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| ce | Chechen | 6,572→6,572 | 0.019 | Wiktionary (Chechen) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| ceb | Cebuano | 16,457→16,457 | 0.05 | Wiktionary (Cebuano) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| ch | Chamorro | 247→247 | 0.001 | Wiktionary (Chamorro) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| chk | Chuukese | 715→715 | 0.002 | Wiktionary (Chuukese) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin starter |
| cho | Choctaw | 1,559→1,559 | 0.005 | Wiktionary (Choctaw) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin |
| chr | Cherokee | 1,961→1,961 | 0.007 | Wiktionary (Cherokee) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin |
| code | language | roots upstream→pack | download MB | source / licence |
|---|---|---|---|---|
| af | Afrikaans | 100,693→70,000 | 0.27 | LibreOffice dictionaries af_ZA, LGPL-2.1+ |
| am | Amharic | 13,740→13,740 | 0.05 | GNU Aspell am 0.03-1 (Ge'ez Frontier Foundation), public domain; wordlist-only |
| an | Aragonese | 51,415→51,415 | 0.28 | LibreOffice dictionaries an_ES, licence in pack dir |
| ar | Arabic | 294,212→70,000 | 0.23 | LibreOffice dictionaries ar (ayaspell), GPL-2.0+/LGPL-2.1+/MPL-1.1 tri-licence |
| as | Assamese | 88,963→70,000 | 0.23 | LibreOffice dictionaries as_IN (Lachit), GPL-3.0 |
| az | Azerbaijani | 19,131→19,131 | 0.07 | GNU Aspell az 0.02-0, GPL-2+; wordlist-only |
| be | Belarusian | 363,130→70,000 | 0.7 | LibreOffice dictionaries be_BY, CC-BY-SA-4.0/LGPL-3.0 |
| bg | Bulgarian | 78,238→70,000 | 0.27 | LibreOffice dictionaries bg_BG, GPL-2.0+ |
| bo | Tibetan | 376→376 | 0.0 | LibreOffice dictionaries bo (Classical Tibetan syllables), CC0 |
| br | Breton | 312,339→70,000 | 0.21 | LibreOffice dictionaries br_FR, LGPL-2.1+ |
| bs | Bosnian | 30,442→30,442 | 0.11 | LibreOffice dictionaries bs_BA, licence in pack dir |
| ca | Catalan | 200,071→70,000 | 0.24 | LibreOffice dictionaries ca, GPL-2.0/LGPL-2.1 |
| ckb | Kurdish (Sorani) | 21,991→21,991 | 0.11 | LibreOffice dictionaries ckb, CC-BY-SA-4.0 (Sina Ahmadi) |
| co | Corsican | 3,655→3,655 | 0.01 | Wiktionary (Corsican) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| cs | Czech | 261,130→70,000 | 0.24 | LibreOffice dictionaries cs_CZ, GPL-2.0 |
| csb | Kashubian | 5,107→5,107 | 0.017 | GNU Aspell csb 0.02-0, GPL-2+; wordlist-only |
| cv | Chuvash | 1,794→1,794 | 0.006 | Wiktionary (Chuvash) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| cy | Welsh | 71,922→70,000 | 0.28 | wooorm dictionary-cy 2.0.0, LGPL-3.0 |
| da | Danish | 158,772→70,000 | 0.28 | LibreOffice dictionaries da_DK, GPL-2.0/LGPL-2.1/MPL-1.1 |
| dak | Dakota | 631→631 | 0.003 | Wiktionary (Dakota) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin starter |
| de | German | 250,836→70,000 | 0.29 | LibreOffice dictionaries de, GPL-2.0/GPL-3.0 (igerman98) |
| dv | Dhivehi | 2,016→2,016 | 0.007 | Wiktionary (Dhivehi) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| dz | Dzongkha | 401→401 | 0.0 | Debian hunspell-dz 0.1.0, CC0-1.0; small list |
| ee | Ewe | 1,077→1,077 | 0.004 | Wiktionary (Ewe) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| el | Greek | 828,806→70,000 | 0.21 | LibreOffice dictionaries el_GR, GPL-2.0/LGPL-2.1/MPL-1.1 |
| eo | Esperanto | 29,377→29,377 | 0.15 | LibreOffice dictionaries eo, licence in pack dir |
| es | Spanish | 55,820→55,820 | 0.23 | LibreOffice dictionaries es, licence in pack dir |
| et | Estonian | 282,173→70,000 | 0.23 | LibreOffice dictionaries et_EE, LGPL-2.1+ |
| eu | Basque | 211,659→70,000 | 0.159 | Wiktionary (Basque) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, pruned to 70,000 shortest forms; wooorm licence unverified, not used |
| fa | Persian | 100,909→70,000 | 0.26 | LibreOffice dictionaries fa_IR (Lilak), Apache-2.0 |
| fi | Finnish | 87,588→70,000 | 0.196 | GNU Aspell fi 0.7-0, GPL-2+; wordlist-only |
| fj | Fijian | 677→677 | 0.002 | Wiktionary (Fijian) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin starter |
| fo | Faroese | 120,717→70,000 | 0.37 | wooorm dictionary-fo 3.0.0, GPL-2.0/LGPL-2.1/MPL-1.1 |
| fr | French | 82,791→70,000 | 0.28 | LibreOffice dictionaries fr_FR, MPL-2.0 (Grammalecte/Dicollecte) |
| fur | Friulian | 36,320→36,320 | 0.14 | wooorm dictionary-fur 2.0.0, GPL-2.0 |
| fy | Western Frisian | 299,459→70,000 | 0.21 | wooorm dictionary-fy 2.0.0, GPL-3.0; upstream .aff 7 MB, pack wordlist-only |
| ga | Irish | 119,505→70,000 | 0.27 | wooorm dictionary-ga 3.0.0 (hunspell-gaeilge), GPL-2.0 |
| gd | Scottish Gaelic | 331,555→70,000 | 0.19 | LibreOffice dictionaries gd_GB, licence in pack dir |
| gez | Ge'ez | 517→517 | 0.002 | Wiktionary (Ge'ez) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| gn | Guarani | 1,827→1,827 | 0.006 | Wiktionary (Guarani) title list via gn.wiktionary.org, CC BY-SA 4.0; wordlist-only |
| gl | Galician | 58,758→58,758 | 0.39 | LibreOffice dictionaries gl, licence in pack dir |
| grc | Ancient Greek | 1,382,940→70,000 | 0.197 | GNU Aspell grc 0.02-0 (Perseus data), GPL-3; wordlist-only |
| grt | Garo | 1,017→1,017 | 0.003 | Wiktionary (Garo) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin starter |
| gu | Gujarati | 168,952→70,000 | 0.22 | LibreOffice dictionaries gu_IN (Utkarsh), GPL |
| gv | Manx | 27,072→27,072 | 0.077 | GNU Aspell gv 0.50-0, GPL-2+; wordlist-only |
| ha | Hausa | 3,703→3,703 | 0.012 | Wiktionary (Hausa) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| haw | Hawaiian | 2,810→2,810 | 0.008 | Wiktionary (Hawaiian) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| hif | Fiji Hindi | 158→158 | 0.001 | Wiktionary (Fiji Hindi) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| hil | Hiligaynon | 3,248→3,248 | 0.01 | Wiktionary (Hiligaynon) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| hop | Hopi | 316→316 | 0.001 | Wiktionary (Hopi) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| hr | Croatian | 53,597→53,597 | 0.22 | LibreOffice dictionaries hr_HR, LGPL-2.1+ |
| hsb | Upper Sorbian | 41,751→41,751 | 0.134 | GNU Aspell hsb 0.02-0, GPL-2+; wordlist-only |
| ht | Haitian Creole | 1,986→1,986 | 0.006 | Wiktionary (Haitian Creole) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only |
| hu | Hungarian | 92,043→70,000 | 0.63 | LibreOffice dictionaries hu_HU, GPL-2.0/LGPL-2.1/MPL-1.1 |
| hy | Armenian | 67,515→67,515 | 0.35 | wooorm dictionary-hy 2.0.0, GPL-2.0/LGPL-2.1/MPL-1.1 tri-licence |
| hyw | Western Armenian | 68,595→68,391 | 0.304 | wooorm dictionary-hyw 2.0.0, GPL-2.0/LGPL-2.1/MPL-1.1 tri-licence |
| ia | Interlingua | 51,078→51,078 | 0.24 | wooorm dictionary-ia 2.0.0, GPL-3.0 |
| id | Indonesian | 46,075→46,075 | 0.17 | LibreOffice dictionaries id (hunspell-id), LGPL-3.0 |
| ie | Interlingue | 23,596→23,502 | 0.091 | wooorm dictionary-ie 2.0.0, Apache-2.0 |
| ig | Igbo | 4,406→4,406 | 0.016 | Wiktionary (Igbo lemmas en.wiktionary + ig.wiktionary titles), CC BY-SA 4.0; wordlist-only |
| ik | Inupiaq | 1,271→1,271 | 0.004 | Wiktionary (Inupiaq) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| ilo | Ilocano | 3,396→3,396 | 0.011 | Wiktionary (Ilocano) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| io | Ido | 59,356→59,356 | 0.132 | Wiktionary (Ido) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| is | Icelandic | 191,830→70,000 | 0.26 | LibreOffice dictionaries is, licence in pack dir |
| it | Italian | 95,346→70,000 | 0.26 | LibreOffice dictionaries it_IT, GPL-3.0 |
| iu | Inuktitut | 359→359 | 0.001 | Wiktionary (Inuktitut) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin starter |
| jam | Jamaican Creole | 749→749 | 0.002 | Wiktionary (Jamaican Creole) POS-category lemma lists via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| jv | Javanese | 3,216→3,216 | 0.009 | Wiktionary (Javanese) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| ka | Georgian | 143,041→70,000 | 0.28 | wooorm dictionary-ka 2.0.0, MIT |
| kab | Kabyle | 299→299 | 0.001 | Wiktionary (Kabyle) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| kbd | Kabardian | 27,534→27,534 | 0.102 | Wiktionary (Kabardian) title list via kbd.wiktionary.org, CC BY-SA 4.0; wordlist-only |
| kg | Kongo | 343→343 | 0.001 | Wiktionary (Kongo) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| kha | Khasi | 208→208 | 0.001 | Wiktionary (Khasi) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| khw | Khowar | 254→254 | 0.001 | Wiktionary (Khowar) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| kk | Kazakh | 54,063→54,063 | 0.25 | Debian hunspell-kk 1.1.2, GPL-2+/LGPL-2.1+/MPL-1.1+ tri-licence |
| km | Khmer | 12,286→12,286 | 0.053 | Wiktionary (Khmer) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| kn | Kannada | 4,220→4,220 | 0.02 | LibreOffice dictionaries kn_IN, GPL-2.0+ (Aspell wordlist) |
| ko | Korean | 99,779→70,000 | 0.26 | LibreOffice dictionaries ko_KR (spellcheck-ko), GPL-3.0; affix file huge upstream, pack is wordlist-first |
| kok | Konkani | 2,853→2,853 | 0.01 | Wiktionary (Konkani) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| krl | Karelian | 18,061→18,061 | 0.046 | Wiktionary (Karelian) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| ks | Kashmiri | 1,810→1,810 | 0.006 | Wiktionary (Kashmiri) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| ku | Kurdish (Kurmanji) | 4,735→4,735 | 0.02 | LibreOffice dictionaries kmr_Latn, GPL-3.0/LGPL-2.1/MPL-1.1 |
| ky | Kyrgyz | 121,790→70,000 | 0.19 | Wiktionary (Kyrgyz) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, pruned to 70,000 shortest forms; Aspell cwl decode unverified, not used |
| la | Latin | 131,778→70,000 | 0.27 | wooorm dictionary-la 2.0.0, GPL-2.0 |
| lb | Luxembourgish | 94,443→70,000 | 0.37 | wooorm dictionary-lb 4.0.0, EUPL-1.1 |
| lg | Luganda | 165→165 | 0.001 | Wiktionary (Luganda) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| li | Limburgish | 6,074→6,074 | 0.018 | Wiktionary (Limburgish) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| lij | Ligurian | 35,299→35,299 | 0.12 | LibreOffice dictionaries lij_IT, licence in pack dir |
| lkt | Lakota | 732→732 | 0.003 | Wiktionary (Lakota) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin starter |
| ln | Lingala | 2,029→2,029 | 0.006 | Wiktionary (Lingala) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| lo | Lao | 30,549→30,549 | 0.13 | LibreOffice dictionaries lo_LA, LGPL |
| lt | Lithuanian | 85,378→70,000 | 0.26 | LibreOffice dictionaries lt_LT, BSD |
| ltg | Latgalian | 8,459→8,459 | 0.071 | wooorm dictionary-ltg 2.0.0, LGPL-2.1 |
| lus | Mizo | 654→654 | 0.002 | Wiktionary (Mizo) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin |
| lv | Latvian | 66,346→66,346 | 0.32 | LibreOffice dictionaries lv_LV, LGPL-2.1 |
| mag | Magahi | 77→77 | 0.0 | Wiktionary (Magahi) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin starter |
| mah | Marshallese | 1,862→1,862 | 0.006 | Wiktionary (Marshallese) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| mai | Maithili | 162→162 | 0.001 | Wiktionary (Maithili lemmas, en.wiktionary), CC BY-SA 4.0; wordlist-only, thin starter |
| mg | Malagasy | 3,547→3,547 | 0.012 | Wiktionary (Malagasy) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| mi | Maori | 25,109→25,109 | 0.08 | GNU Aspell mi 0.50-0 (OpenOffice.org Maori), LGPL-2.1+; wordlist-only |
| min | Minangkabau | 207→207 | 0.001 | Wiktionary (Minangkabau) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| mk | Macedonian | 65,597→65,597 | 0.65 | wooorm dictionary-mk 2.0.0, GPL-3.0 |
| ml | Malayalam | 142,590→70,000 | 0.34 | Debian hunspell-ml 0.1-3 (SMC), GPL-3+ |
| mni | Manipuri | 440→440 | 0.002 | Wiktionary (Manipuri) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin, Meetei Mayek only |
| moh | Mohawk | 1,466→1,466 | 0.005 | Wiktionary (Mohawk) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin |
| mr | Marathi | 43,697→43,697 | 0.2 | LibreOffice dictionaries mr_IN, GPL-2.0 |
| ms | Malay | 17,373→17,373 | 0.06 | GNU Aspell ms 0.50-0 (MIMOS ms_MY), GFDL-1.2/OpenOffice PDL dual no invariant sections; wordlist-only |
| mt | Maltese | 837,382→70,000 | 0.175 | GNU Aspell mt 0.50-0, LGPL; wordlist-only |
| my | Burmese | 8,493→8,493 | 0.037 | Wiktionary (Burmese) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| myv | Erzya | 3,138→3,138 | 0.01 | Wiktionary (Erzya) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| na | Nauruan | 119→119 | 0.001 | Wiktionary (Nauruan) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| nah | Nahuatl | 9,872→9,872 | 0.034 | Wiktionary (Nahuatl) title list via nah.wiktionary.org, CC BY-SA 4.0; wordlist-only |
| nap | Neapolitan | 3,034→3,034 | 0.008 | Wiktionary (Neapolitan) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| nds | Low German | 9,543→9,296 | 0.042 | wooorm dictionary-nds 2.0.0, GPL-3.0 |
| ne | Nepali | 34,543→34,543 | 0.15 | LibreOffice dictionaries ne_NP (Madan Puraskar Pustakalaya), LGPL-2.1 |
| niu | Niuean | 103→103 | 0.001 | Wiktionary (Niuean) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| nl | Dutch | 176,750→70,000 | 0.3 | LibreOffice dictionaries nl_NL, BSD/GPL/LGPL (OpenTaal) |
| no | Norwegian | 708,615→70,000 | 0.17 | LibreOffice dictionaries no, GPL-2.0 |
| nr | Southern Ndebele | 536→536 | 0.002 | Wiktionary (Southern Ndebele) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| nv | Navajo | 28,925→28,925 | 0.097 | Wiktionary (Navajo) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| ny | Chichewa | 2,996→2,996 | 0.01 | Wiktionary (Chichewa) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| oc | Occitan | 86,478→70,000 | 0.24 | LibreOffice dictionaries oc_FR, licence in pack dir |
| oj | Ojibwe | 7,535→7,535 | 0.021 | Wiktionary (Ojibwe) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| om | Oromo | 1,734→1,734 | 0.005 | Wiktionary (Oromo) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin |
| or | Odia | 2,080→2,080 | 0.008 | Wiktionary (Odia) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| os | Ossetian | 1,333→1,333 | 0.005 | Wiktionary (Ossetian) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin |
| pa | Punjabi | 2,045→2,045 | 0.01 | LibreOffice dictionaries pa_IN, GPL-2.0-or-later (Fedora metadata); small wordlist, Shahmukhi (Arabic script) variant planned |
| pau | Palauan | 279→279 | 0.001 | Wiktionary (Palauan) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| pi | Pali | 11,361→11,361 | 0.034 | Wiktionary (Pali) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, Devanagari forms only |
| pl | Polish | 348,901→70,000 | 0.29 | LibreOffice dictionaries pl_PL, GPL/LGPL/MPL tri-licence |
| pon | Pohnpeian | 600→600 | 0.002 | Wiktionary (Pohnpeian) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin starter |
| ps | Pashto | 3,791→3,791 | 0.011 | Wiktionary (Pashto) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| pt | Portuguese | 312,249→70,000 | 0.34 | LibreOffice dictionaries pt_BR, LGPL-3.0 |
| qu | Quechua | 281,069→70,000 | 0.167 | Wiktionary (Quechua) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| rap | Rapa Nui | 315→315 | 0.001 | Wiktionary (Rapa Nui) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| rw | Kinyarwanda | 311→311 | 0.001 | Wiktionary (Kinyarwanda) title list via rw.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| rm | Romansh | 4,777→4,777 | 0.012 | Wiktionary (Romansh) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| ro | Romanian | 173,668→70,000 | 0.23 | LibreOffice dictionaries ro, GPL-2.0/LGPL-2.1/MPL-1.1 |
| ru | Russian | 146,269→70,000 | 0.29 | LibreOffice dictionaries ru_RU, LGPL-3.0 |
| sa | Sanskrit | 233,353→70,000 | 0.216 | Wiktionary (Sanskrit) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| sah | Sakha | 5,217→5,217 | 0.018 | Wiktionary (Yakut) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| sat | Santali | 4,099→4,099 | 0.013 | Wiktionary (Santali, Ol Chiki) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| sc | Sardinian | 3,883→3,883 | 0.01 | Wiktionary (Sardinian) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| scn | Sicilian | 8,728→8,728 | 0.024 | Wiktionary (Sicilian) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| sd | Sindhi | 1,646→1,646 | 0.005 | Wiktionary (Sindhi) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| se | Northern Sami | 4,018→4,018 | 0.014 | Wiktionary (Northern Sami) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only |
| shn | Shan | 3,028→3,028 | 0.014 | Wiktionary (Shan) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, no word spaces |
| si | Sinhala | 30,319→30,319 | 0.28 | LibreOffice dictionaries si_LK, GPL-3.0 |
| sid | Sidamo | 280→280 | 0.001 | Wiktionary (Sidamo) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| sk | Slovak | 158,070→70,000 | 0.27 | LibreOffice dictionaries sk_SK, GPL-2.0/LGPL-2.1/MPL-1.1 |
| skr | Saraiki | 323→323 | 0.001 | Wiktionary (Saraiki) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| sl | Slovenian | 246,856→70,000 | 0.23 | LibreOffice dictionaries sl_SI, GPL/LGPL |
| sm | Samoan | 545→545 | 0.002 | Wiktionary (Samoan) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin starter |
| sn | Shona | 1,296→1,296 | 0.004 | Wiktionary (Shona) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin |
| so | Somali | 2,883→2,883 | 0.008 | Wiktionary (Somali) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| sq | Albanian | 229,505→70,000 | 0.22 | LibreOffice dictionaries sq_AL, licence in pack dir |
| sr | Serbian | 194,657→70,000 | 0.39 | LibreOffice dictionaries sr, GPL-2.0+/LGPL-2.1+/MPL-1.1/CC-BY-SA-3.0 |
| ss | Swazi | 4,624→4,624 | 0.015 | Wiktionary (Swazi) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| st | Southern Sotho | 913→913 | 0.003 | Wiktionary (Sotho) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin |
| su | Sundanese | 2,354→2,354 | 0.008 | Wiktionary (Sundanese) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| sv | Swedish | 268,899→70,000 | 0.3 | LibreOffice dictionaries sv_SE, LGPL-3.0 |
| sw | Swahili | 67,900→67,900 | 0.23 | LibreOffice dictionaries sw_TZ, licence in pack dir |
| ta | Tamil | 83,250→70,000 | 0.28 | LibreOffice dictionaries ta_IN, MPL-1.1 |
| tcy | Tulu | 272→272 | 0.001 | Wiktionary (Tulu) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| te | Telugu | 125,082→70,000 | 0.26 | LibreOffice dictionaries te_IN (IndLinux Aspell adaptation), GPL-2.0+ |
| tet | Tetum | 678→678 | 0.002 | Wiktionary (Tetum) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin |
| tg | Tajik | 9,855→9,855 | 0.032 | Wiktionary (Tajik) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| th | Thai | 49,908→49,908 | 0.24 | LibreOffice dictionaries th_TH (LEXiTRON/libthai), LGPL; no word spaces — warning-only token check |
| ti | Tigrinya | 3,804→3,804 | 0.012 | Wiktionary (Tigrinya) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| tk | Turkmen | 56,767→56,767 | 0.31 | wooorm dictionary-tk 3.0.0, Apache-2.0 |
| tl | Tagalog | 16,365→16,365 | 0.06 | Debian aspell-tl 0.4-0 (tl-wordlist), GPL-2+; wordlist-only |
| tn | Tswana | 331→331 | 0.001 | Wiktionary (Tswana) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| to | Tongan | 387→387 | 0.001 | Wiktionary (Tongan) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin starter |
| tpi | Tok Pisin | 1,602→1,602 | 0.005 | Wiktionary (Tok Pisin) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only |
| tr | Turkish | 75,909→70,000 | 0.17 | LibreOffice dictionaries tr_TR (tdd-ai hunspell-tr), MPL-2.0; upstream 35 MB pruned for pack |
| ts | Tsonga | 372→372 | 0.001 | Wiktionary (Tsonga) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| tt | Tatar | 16,229→16,229 | 0.045 | Wiktionary (Tatar) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| tyv | Tuvan | 4,816→4,816 | 0.014 | Wiktionary (Tuvan) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| udm | Udmurt | 19,081→19,081 | 0.056 | Wiktionary (Udmurt) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| ug | Uyghur | 162,257→70,000 | 0.194 | Wiktionary (Uyghur) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, pruned to 70,000 shortest forms |
| uk | Ukrainian | 337,053→70,000 | 0.31 | LibreOffice dictionaries uk_UA, GPL-3.0 |
| ur | Urdu | 14,302→14,647 | 0.042 | Wiktionary (Urdu) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only; +345 Talkvia-authored common words/names/verb forms (2026-12-22 grammar round) |
| uz | Uzbek (Cyrillic) | 97,000→70,000 | 0.28 | Debian uzbek-wordlist 0.6, GPL-2+; Cyrillic wordlist (Latin Uzbek planned), wordlist-only |
| ve | Venda | 382→382 | 0.001 | Wiktionary (Venda) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| vec | Venetian | 4,828→4,828 | 0.016 | Wiktionary (Venetian) title list via vec.wiktionary.org, CC BY-SA 4.0; wordlist-only |
| vi | Vietnamese | 6,631→6,631 | 0.02 | LibreOffice dictionaries vi, GPL-2.0 |
| wa | Walloon | 108,063→70,000 | 0.174 | GNU Aspell wa 0.50-0, GPL; wordlist-only |
| wal | Wolaytta | 523→523 | 0.002 | Wiktionary (Wolaytta) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin starter |
| wo | Wolof | 681→681 | 0.002 | Wiktionary (Wolof) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, thin |
| yi | Yiddish | 74,125→70,000 | 0.213 | GNU Aspell yi 0.01.1-1, GPL-2+; wordlist-only |
| xh | Xhosa | 15,149→15,149 | 0.048 | Wiktionary (Xhosa) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| yo | Yoruba | 7,574→7,574 | 0.026 | Wiktionary (Yoruba) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| yua | Yucatec Maya | 501→501 | 0.002 | Wiktionary (Yucatec Maya) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| za | Zhuang | 2,407→2,407 | 0.009 | Wiktionary (Zhuang) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |
| zgh | Moroccan Tamazight | 999→999 | 0.004 | Wiktionary (Moroccan Tamazight) Tifinagh title list via zgh.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter |
| zu | Zulu | 31,211→31,211 | 0.088 | Wiktionary (Zulu) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only |

Registry total: {'total': 269, 'status': {'core': 3, 'pack': 141, 'planned': 120, 'segmenter': 3, 'blocked': 2}, 'region': {'asia': 110, 'global': 5, 'europe': 68, 'africa': 36, 'americas': 26, 'oceania': 24}, 'tier': {1: 5, 2: 29, 3: 235}, 'pack_mb_total': 27.8}

Blocked/not bundled: Mongolian (readme restricts
redistribution), Hebrew (AGPL-3.0+), Guarani (LibreOffice
dictionary licence text not in package; no kaikki file),
Kinyarwanda (affix-generated, 38 MB .aff — too heavy).
Basque and Kyrgyz shipped batch 5 from Wiktionary CC
BY-SA (wooorm licence text and Aspell cwl decode remain
unverified and unused). Urdu shipped
batch 3 from Wiktionary CC BY-SA (hunspell-ur still not
bundled: licence text unverifiable). Odia/Sanskrit/Finnish/
Zulu/Khmer/Burmese/Pashto/Javanese/Sundanese/Hausa/Yoruba/
Quechua shipped batch 3 from Wiktionary/Aspell after
LibreOffice/wooorm/Debian had no clean hunspell source.
Still planned (no clean source verified yet): fil,
haw, sm, to, fj, vec, se, min, ht, gn, ay, nah, kha and
the rest of the Planned list.
Chinese/Japanese/Cantonese need a segmenter, never flagged.
