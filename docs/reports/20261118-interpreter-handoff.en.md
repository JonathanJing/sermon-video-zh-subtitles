# Two pipelines, one 180-page book

**What we did, what we held ourselves to, and what you can take**

Jonathan — this is the longer version of my reply. It is not a review of Interpreter. It is the record of our own attempt at
the same book, written down honestly enough that you can decide which parts are worth copying and which parts are not.
Everything below is measured from the files, not remembered.

---

## 1. The process, as it actually happened

| When | What | Evidence |
|---|---|---|
| 2026-10-24 11:07 PT | One prompt: "can you translate this whole series guide, for local analysis" | single user turn |
| 11:22 PT | Whole book translated — 180 pages, ~20,000 words, **14 min 25 s** | one agent run, Claude Fable 5.1 |
| 11:45 PT | Model **refused** to produce the PDF: the church holds the copyright | the only authorisation gate we had |
| 11:28–20:08 PT | Layout engineering by hand: extract blocks → page-type map → HTML/CSS → headless Chrome | 194-page PDF |
| 2026-10-29 20:04 → 10-30 08:32 | Rebuilt as **in-place replacement**: redact the English, insert Chinese into the same boxes | 180 pages, page-for-page |

What we did **not** have: a per-page schema, a review pass, a scripture audit, a term audit, a triage layer, a cost log,
a review UI, or a human review. Your process is better than ours on every one of those. That is the honest headline.

And the 194 → 180 lesson is worth more than the code: **rebuilding the page in HTML changes the page count.** Cross-references
break, and "page for page" stops being true. In-place replacement is the only route that keeps a 180-page book 180 pages.

## 2. The standards we held ourselves to

These came *after* the translation, out of things that went wrong. They are the part we would actually hand over.

**1. Bind every artifact to its inputs by hash.** Source PDF hash, page range, model + prompt identity, review receipts.
If the source changes, every downstream claim is invalid — and you can prove which one changed.

**2. Keep three sentences apart.** "Passes its own checks." "Human-sampled." "Human-approved." A machine waiver never
becomes the third one: `humanApproval=false`, the record says `review=waived`, and the artifact shows a disclosure.
The distance between sentence one and sentence three is where a church gets hurt.

**3. Assert content-level invariants, not visual similarity.** A page that *looks* right can be missing a verse. Ours:
page count and size; every page's verse set **equal** to the source page's verse set (no gap, no duplicate, no overflow);
TOC page numbers point at the right pages; no source-language words left; every glyph used is inside the subset.

**4. Fit is a report, never a silent decision.** Anything scaled below 0.85 gets a row. A human then chooses: rewrite the
sentence, widen the box, or accept it. Silent shrinking is invisible to a reviewer, and it is the one failure mode that
survives every visual check.

**5. For languages you don't speak, back-translate.** Target text → English, compared against the frozen English unit by
unit: omission, addition, negation, number, name, scripture reference, meaning shift. A unit with no back-translation
result cannot pass. This is how we ship Korean and Spanish without reading either.

**6. Calibrate your own checkers with seeded errors.** Inject known faults into a clean build — wrong book, shifted
ordinal, dropped half-sentence, swapped names, swapped quantities — and measure what your checks actually catch.
Our bar: ≥95% overall, ≥90% per class, ≤10% false positives on clean pages. Without this number, "passes its own checks"
is a statement about the checks, not about the book.

**7. Record the authorisation, and put the disclosure in the artifact.** Who licensed what, for which channel, in which
language. And one page the reader can see: machine translation, no human review, which Bible edition, copyright, not an
official publication. Our page 2; your books don't have one.

## 3. What we measured in your two books

Same source, same 180 pages, same 504 × 720 pt. Fidelity first, because it is the part that holds up:

- **Verse-per-page placement: exact.** All 31 chapter pages carry the same verses as the English, page for page. Zero diffs.
  This is the hardest thing to get right and you got it.
- In-prose CUV quotations: six checked word for word, all conformant. Your scripture audit works.

Then the layout deltas:

| | Interpreter (zh) | ours |
|---|---|---|
| Chapter column ends vs English | avg **164 pt** short, worst 323 pt | avg 64 pt, worst 234 pt |
| Body / scripture size | 9.1 / 10.0 pt (English 9.8 / 10.8) | 9.8 / 10.0–11.7 pt |
| Label bars on p46 | rect identical to English, 77 pt wider than the Chinese text | — |
| Embedded font names | all weights named "Thin" / "ExtraLight" | correct per weight |
| Glyph fallback | 4 chars in Droid Sans Fallback (p24, p92, p105, p172) | 0 |
| Bookmarks / metadata / disclosure | none | 44 / yes / page 2 |

Two source artifacts in the CUV import, worth checking against the church's pew Bible: 1:15 reads 锻链 where the 1919
CUV has 锻炼, and every 神 carries a U+3000 before it (~74 places), including right after an opening quote.

## 4. What you can take, in the order I'd do it

1. **Let the fit grow.** Search 100→118%, pick the size from the *densest* page of each chapter run, keep it uniform per
   week. This alone removes most of the 164 pt.
2. **Re-fit label chips to the new text bbox**, not just to the new position. p46 shows the mechanism.
3. **Let table cells wrap before they shrink.** You already know this one; the ordering of the two rules is the fix.
4. **Add verse-set equality.** Cheap, deterministic, and it is the check that would catch a silent loss.
5. **Back-translation + seeded errors** (§2.5, §2.6). This is your question 1, and it does not need a labelled set.
6. **Subset after merge**, or assert glyph coverage per unit. That is what the four Droid characters are telling you.
7. **Regenerate the font name table after instancing** (`fontTools` name table / `setName`), or nobody downstream can
   tell your 300 from your 900.
8. **Turn the layout report into a decision list** a reviewer can act on, with the page and the unit id.
9. **One disclosure page**, plus bookmarks and metadata. The original has neither, so this is additive, not corrective.
10. **Static CJK typography**, if you ever take the HTML route: separate `@font-face` per weight (Chrome turns variable
    fonts into Type3), `text-align: justify`, `text-justify: inter-ideograph`, `line-break: strict`,
    `text-spacing-trim: trim-start`, leading ≈1.8 for scripture.

## 5. What we would take from you

Click-to-edit with `Intl.Segmenter` word boundaries for Chinese; character offsets that map back into tagged markup without
losing tags; the 409 on overlapping edits; and the triage layer that turns hundreds of machine flags into fifty questions a
volunteer can answer. We have the first two only for subtitles, and nothing like the third.

## 6. Limits

One book, one source language pair, one target language. No general engine, no review UI, no human review. Our Chinese
edition is machine translation with a disclosure page, exactly like yours — we are a second, independent measurement of
the same problem, not a higher standard. Where your process is better, it is better, and worth saying out loud.
