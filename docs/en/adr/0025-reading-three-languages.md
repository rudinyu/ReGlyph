# ADR 0025: Reading Japanese, Traditional and Simplified Chinese

[中文](../../adr/0025-reading-three-languages.md)

Date: 2026-12-27 · Status: accepted, implemented

## Background

The recognition model knows Traditional and Simplified Chinese and Japanese at once and looks at one character's shape at a time. In poor print:

- Traditional and Japanese characters are read as Simplified: 額→额, 請→请, 稅→税.
- In Japanese, characters of the same shape are confused: ニ/二, カ/力, タ/夕, ー/一. Small ones (ィ, ュ) and the first or last of a line are left out.
- The thousands separator of an amount is read as a decimal point.

The rule so far was to mark and never change (architecture plan, section 4). The user asked for these three languages to be read as well as possible.

## Decision

### 1. Choose among the model's own candidates

The model has a second and a third choice for each character, and the right one is nearly always among them. `ocr/choose.py` first tells the language of the page, then whether to take a later choice.

**This is not a conversion between scripts.** A choice needs evidence in the picture: a probability of 0.02 or more for the other form. The measurements behind it (synthetic pictures):

| | Other form at 0.02 or more |
|---|---|
| Characters printed in Simplified Chinese | 1 of 1,938 |
| Traditional or Japanese ones read as Simplified | 66 of 75 |

- Simplified text quoted in a Traditional document stays as printed.
- Nothing is done the other way round: no Simplified character was read as Traditional.
- Every character chosen this way is marked `other_reading`, has a confidence below 0.8 and keeps the first reading; the app lists it (请→請) for checking.
- The cache holds the model's own reading and its candidates; the choice is made just before the result goes to the app. Readings corrected by hand before still apply.
- Without enough evidence the old rule holds: marked only.

For Japanese:

- Its own forms (会, 国, 学) are not taken for Simplified Chinese. Japanese pages used to be marked wrongly for it.
- Katakana and the Han characters of the same shape are told by what stands beside them.
- T before a postcode becomes 〒; Y and S before an amount become ￥ and $, but not in part numbers such as YS150.
- On a page or in a document with both Japanese and Chinese, the Traditional characters of a line without kana are neither changed nor marked.

### 2. Where needed, read a line again with a margin of plain paper

The lines found are cut close to the ink, and the model leaves out characters at the edge and small ones. With a margin of 0.35 of the line's height far fewer are lost.

Latin letters and figures get worse with it (they become narrower: Annual is read as Anual), so it is only for:

- lines with kana. From its second batch on, a Japanese page is read with the margin at once, not twice.
- lines mostly of Chinese read with a confidence below 0.9, and only when the new reading is surer and does not go into the other script.

## Results

Error rates on sentences not used for tuning (generated pictures; 24 sheets for each language, in clean, scan and fax quality):

| | Before | Now | Small model: before | Small model: now |
|---|---|---|---|---|
| Japanese | 4.97% | 1.75% | 6.87% | 2.58% |
| Traditional | 6.13% | 3.65% | 9.44% | 6.31% |
| Simplified | 1.07% | 0.61% | 1.65% | 1.35% |
| English | 7.68% | 7.68% | 5.31% | 5.31% |

Scan quality alone: Japanese 2.84% → 0.43%, Traditional 2.84% → 0.68%, Simplified 0.42% → 0.21%. The small model is the one for computers without AVX2. Reading a Japanese page takes about 10 to 30% longer, a Chinese one about the same.

## Limits

- The figures come from generated pictures. **No real Japanese document has been tried.**
- 髙 (a variant) is still read as 高; the model is sure of it, so it cannot be recovered.
- Fax quality still has many errors (about 10% for Traditional).
- Korean cannot be read: the model has no hangul, and another one would be needed.

## Not taken

Blurring, enlarging, removing specks, changing the width, and the best of several readings: hardly any help. A margin for every line: worse for English.
