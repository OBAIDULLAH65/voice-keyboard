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
huge upstream .aff). Pruning means rare words become amber
warnings, never red errors.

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
| cs | Czech | 261,130→70,000 | 0.24 | LibreOffice dictionaries cs_CZ, GPL-2.0 |
| cy | Welsh | 71,922→70,000 | 0.28 | wooorm dictionary-cy 2.0.0, LGPL-3.0 |
| da | Danish | 158,772→70,000 | 0.28 | LibreOffice dictionaries da_DK, GPL-2.0/LGPL-2.1/MPL-1.1 |
| de | German | 250,836→70,000 | 0.29 | LibreOffice dictionaries de, GPL-2.0/GPL-3.0 (igerman98) |
| dz | Dzongkha | 401→401 | 0.0 | Debian hunspell-dz 0.1.0, CC0-1.0; small list |
| el | Greek | 828,806→70,000 | 0.21 | LibreOffice dictionaries el_GR, GPL-2.0/LGPL-2.1/MPL-1.1 |
| eo | Esperanto | 29,377→29,377 | 0.15 | LibreOffice dictionaries eo, licence in pack dir |
| es | Spanish | 55,820→55,820 | 0.23 | LibreOffice dictionaries es, licence in pack dir |
| et | Estonian | 282,173→70,000 | 0.23 | LibreOffice dictionaries et_EE, LGPL-2.1+ |
| fa | Persian | 100,909→70,000 | 0.26 | LibreOffice dictionaries fa_IR (Lilak), Apache-2.0 |
| fo | Faroese | 120,717→70,000 | 0.37 | wooorm dictionary-fo 3.0.0, GPL-2.0/LGPL-2.1/MPL-1.1 |
| fr | French | 82,791→70,000 | 0.28 | LibreOffice dictionaries fr_FR, MPL-2.0 (Grammalecte/Dicollecte) |
| fur | Friulian | 36,320→36,320 | 0.14 | wooorm dictionary-fur 2.0.0, GPL-2.0 |
| fy | Western Frisian | 299,459→70,000 | 0.21 | wooorm dictionary-fy 2.0.0, GPL-3.0; upstream .aff 7 MB, pack wordlist-only |
| ga | Irish | 119,505→70,000 | 0.27 | wooorm dictionary-ga 3.0.0 (hunspell-gaeilge), GPL-2.0 |
| gd | Scottish Gaelic | 331,555→70,000 | 0.19 | LibreOffice dictionaries gd_GB, licence in pack dir |
| gl | Galician | 58,758→58,758 | 0.39 | LibreOffice dictionaries gl, licence in pack dir |
| gu | Gujarati | 168,952→70,000 | 0.22 | LibreOffice dictionaries gu_IN (Utkarsh), GPL |
| hr | Croatian | 53,597→53,597 | 0.22 | LibreOffice dictionaries hr_HR, LGPL-2.1+ |
| hu | Hungarian | 92,043→70,000 | 0.63 | LibreOffice dictionaries hu_HU, GPL-2.0/LGPL-2.1/MPL-1.1 |
| hy | Armenian | 67,515→67,515 | 0.35 | wooorm dictionary-hy 2.0.0, GPL-2.0/LGPL-2.1/MPL-1.1 tri-licence |
| ia | Interlingua | 51,078→51,078 | 0.24 | wooorm dictionary-ia 2.0.0, GPL-3.0 |
| id | Indonesian | 46,075→46,075 | 0.17 | LibreOffice dictionaries id (hunspell-id), LGPL-3.0 |
| is | Icelandic | 191,830→70,000 | 0.26 | LibreOffice dictionaries is, licence in pack dir |
| it | Italian | 95,346→70,000 | 0.26 | LibreOffice dictionaries it_IT, GPL-3.0 |
| ka | Georgian | 143,041→70,000 | 0.28 | wooorm dictionary-ka 2.0.0, MIT |
| kk | Kazakh | 54,063→54,063 | 0.25 | Debian hunspell-kk 1.1.2, GPL-2+/LGPL-2.1+/MPL-1.1+ tri-licence |
| kn | Kannada | 4,220→4,220 | 0.02 | LibreOffice dictionaries kn_IN, GPL-2.0+ (Aspell wordlist) |
| ko | Korean | 99,779→70,000 | 0.26 | LibreOffice dictionaries ko_KR (spellcheck-ko), GPL-3.0; affix file huge upstream, pack is wordlist-first |
| ku | Kurdish (Kurmanji) | 4,735→4,735 | 0.02 | LibreOffice dictionaries kmr_Latn, GPL-3.0/LGPL-2.1/MPL-1.1 |
| la | Latin | 131,778→70,000 | 0.27 | wooorm dictionary-la 2.0.0, GPL-2.0 |
| lb | Luxembourgish | 94,443→70,000 | 0.37 | wooorm dictionary-lb 4.0.0, EUPL-1.1 |
| lij | Ligurian | 35,299→35,299 | 0.12 | LibreOffice dictionaries lij_IT, licence in pack dir |
| lo | Lao | 30,549→30,549 | 0.13 | LibreOffice dictionaries lo_LA, LGPL |
| lt | Lithuanian | 85,378→70,000 | 0.26 | LibreOffice dictionaries lt_LT, BSD |
| lv | Latvian | 66,346→66,346 | 0.32 | LibreOffice dictionaries lv_LV, LGPL-2.1 |
| mi | Maori | 25,109→25,109 | 0.08 | GNU Aspell mi 0.50-0 (OpenOffice.org Maori), LGPL-2.1+; wordlist-only |
| mk | Macedonian | 65,597→65,597 | 0.65 | wooorm dictionary-mk 2.0.0, GPL-3.0 |
| ml | Malayalam | 142,590→70,000 | 0.34 | Debian hunspell-ml 0.1-3 (SMC), GPL-3+ |
| mr | Marathi | 43,697→43,697 | 0.2 | LibreOffice dictionaries mr_IN, GPL-2.0 |
| ms | Malay | 17,373→17,373 | 0.06 | GNU Aspell ms 0.50-0 (MIMOS ms_MY), GFDL-1.2/OpenOffice PDL dual no invariant sections; wordlist-only |
| ne | Nepali | 34,543→34,543 | 0.15 | LibreOffice dictionaries ne_NP (Madan Puraskar Pustakalaya), LGPL-2.1 |
| nl | Dutch | 176,750→70,000 | 0.3 | LibreOffice dictionaries nl_NL, BSD/GPL/LGPL (OpenTaal) |
| no | Norwegian | 708,615→70,000 | 0.17 | LibreOffice dictionaries no, GPL-2.0 |
| oc | Occitan | 86,478→70,000 | 0.24 | LibreOffice dictionaries oc_FR, licence in pack dir |
| pa | Punjabi | 2,045→2,045 | 0.01 | LibreOffice dictionaries pa_IN, GPL-2.0-or-later (Fedora metadata); small wordlist, Shahmukhi (Arabic script) variant planned |
| pl | Polish | 348,901→70,000 | 0.29 | LibreOffice dictionaries pl_PL, GPL/LGPL/MPL tri-licence |
| pt | Portuguese | 312,249→70,000 | 0.34 | LibreOffice dictionaries pt_BR, LGPL-3.0 |
| ro | Romanian | 173,668→70,000 | 0.23 | LibreOffice dictionaries ro, GPL-2.0/LGPL-2.1/MPL-1.1 |
| ru | Russian | 146,269→70,000 | 0.29 | LibreOffice dictionaries ru_RU, LGPL-3.0 |
| si | Sinhala | 30,319→30,319 | 0.28 | LibreOffice dictionaries si_LK, GPL-3.0 |
| sk | Slovak | 158,070→70,000 | 0.27 | LibreOffice dictionaries sk_SK, GPL-2.0/LGPL-2.1/MPL-1.1 |
| sl | Slovenian | 246,856→70,000 | 0.23 | LibreOffice dictionaries sl_SI, GPL/LGPL |
| sq | Albanian | 229,505→70,000 | 0.22 | LibreOffice dictionaries sq_AL, licence in pack dir |
| sr | Serbian | 194,657→70,000 | 0.39 | LibreOffice dictionaries sr, GPL-2.0+/LGPL-2.1+/MPL-1.1/CC-BY-SA-3.0 |
| sv | Swedish | 268,899→70,000 | 0.3 | LibreOffice dictionaries sv_SE, LGPL-3.0 |
| sw | Swahili | 67,900→67,900 | 0.23 | LibreOffice dictionaries sw_TZ, licence in pack dir |
| ta | Tamil | 83,250→70,000 | 0.28 | LibreOffice dictionaries ta_IN, MPL-1.1 |
| te | Telugu | 125,082→70,000 | 0.26 | LibreOffice dictionaries te_IN (IndLinux Aspell adaptation), GPL-2.0+ |
| th | Thai | 49,908→49,908 | 0.24 | LibreOffice dictionaries th_TH (LEXiTRON/libthai), LGPL; no word spaces — warning-only token check |
| tk | Turkmen | 56,767→56,767 | 0.31 | wooorm dictionary-tk 3.0.0, Apache-2.0 |
| tl | Tagalog | 16,365→16,365 | 0.06 | Debian aspell-tl 0.4-0 (tl-wordlist), GPL-2+; wordlist-only |
| tr | Turkish | 75,909→70,000 | 0.17 | LibreOffice dictionaries tr_TR (tdd-ai hunspell-tr), MPL-2.0; upstream 35 MB pruned for pack |
| uk | Ukrainian | 337,053→70,000 | 0.31 | LibreOffice dictionaries uk_UA, GPL-3.0 |
| uz | Uzbek (Cyrillic) | 97,000→70,000 | 0.28 | Debian uzbek-wordlist 0.6, GPL-2+; Cyrillic wordlist (Latin Uzbek planned), wordlist-only |
| vi | Vietnamese | 6,631→6,631 | 0.02 | LibreOffice dictionaries vi, GPL-2.0 |

Registry total: {'total': 262, 'status': {'core': 3, 'blocked': 3, 'pack': 79, 'planned': 174, 'segmenter': 3}, 'region': {'asia': 110, 'global': 4, 'europe': 62, 'africa': 36, 'americas': 26, 'oceania': 24}, 'tier': {1: 5, 2: 29, 3: 228}, 'pack_mb_total': 24.6}

Blocked/not bundled: Urdu (licence text unverifiable),
Mongolian (readme restricts redistribution), Hebrew
(AGPL-3.0+), Odia/Sanskrit/Guarani (licence text not in
package), Finnish (Voikko, not in LibreOffice dictionaries),
Zulu (hyphenation only upstream), Basque (wooorm package has
no licence file, readme claim only), Kinyarwanda (affix-
generated, 38 MB .aff — too heavy), Kyrgyz (Aspell GPL-2+ in
package but cwl decode unverified, 201/8,513 words corrupt).
Checked 2026-12-22, no clean hunspell source found in
LibreOffice/wooorm/Debian for km, my, ps, jv, su, tg, ha, yo,
ig, qu, haw, sm, to, fj, fil — still planned. Chinese/
Japanese/Cantonese need a segmenter and are never flagged.
