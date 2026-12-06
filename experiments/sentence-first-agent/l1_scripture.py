#!/usr/bin/env python3
"""Layer 1 scripture spans: find where the speaker reads scripture aloud, and align it to verses.

    anchor-manifest.json (+ declared passages) -> scripture.json (sermon-scripture-alignment-v1)

Design: docs/design/l1-scripture-alignment.zh.md. The English text and the timeline are never
changed here; this step only marks units and binds them to verses.

1. Candidate chapters come from what the sermon says on its surface ("Revelation chapter 21",
   "Ecclesiastes 3:11") and from the passages declared with --passage (the week's reading). A
   mentioned chapter also brings the next one, because readings run on across chapters.
2. A unit is a reading unit when most of its content words are found in up to three consecutive
   verses of one candidate chapter, measured against the pinned World English Bible (public
   domain, data/scripture/eng-web.coverage.json). The speaker reads another translation, so the
   measure is the repository's existing content-word coverage (english_scripture_coverage), not
   exact token equality.
3. Consecutive reading units of one chapter form a span. Inside the span every word is labelled
   with a verse by a monotone alignment (verse numbers never go back), so each verse gets the
   word-level start and end of its own words, and each boundary that falls inside a unit, or a
   verse that runs over several units, is reported.
4. Each verse is then measured with english_scripture_coverage.coverage: a span is a
   direct_quote only when every verse in it is read whole; otherwise it is a partial_quote,
   which is translated as spoken downstream.

Everything here is machine evidence: every span carries humanApproval=false and a status of
`proposed` (clean) or `pending` (a reason needs a person). Only the English review turns a span
into `confirmed`; Layer 2 replaces confirmed direct quotes only. A rerun on the same inputs
writes the same bytes: no clock, no randomness, no network.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any
import unicodedata

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import cuv_scripture  # noqa: E402
from scripts import english_scripture_coverage as coverage_lib  # noqa: E402
from scripts.build_scripture_index import BOOKS  # noqa: E402

SCHEMA = "sermon-scripture-alignment-v1"
VERSION = "2026-11-29-v2"                                 # v2: declared passages may span chapters and use the title table's spelling

# A reading unit: at least this share of its distinct content words, and at least this many of
# them, are found in a window of up to WINDOW_VERSES consecutive verses.
UNIT_PRECISION_MIN = 0.6
UNIT_HITS_MIN = 3
WINDOW_VERSES = 3
# A verse at the edge of a span stays in it only when this share of its content words was heard.
EDGE_VERSE_COVERAGE_MIN = 0.25
# A span is kept only when at least one verse in it reaches the whole-verse coverage floor.
SPAN_VERSE_COVERAGE_MIN = coverage_lib.WHOLE_VERSE_COVERAGE_MIN
# ... unless every unit of the run is a strong reading unit (a fragment read aloud).
STRONG_UNIT_PRECISION = 0.8
STRONG_UNIT_HITS = 4

_ENGLISH_ALIASES = {"PSA": ("Psalm",), "SOL": ("Song of Solomon",), "REV": ("Revelations",),
                    "PHI": ("Philippians",), "JAM": ("James",)}
_NUM = rf"(?:\d+|(?:{cuv_scripture._EN_NUMBER_PATTERN})(?:(?:\s+|-)(?:{cuv_scripture._EN_NUMBER_PATTERN}))*)"
_ORDINAL = r"(?:[123]|1st|2nd|3rd|first|second|third)"


def _book_names() -> str:
    names = set()
    for code, (english, _chinese) in BOOKS.items():
        names.add(re.sub(r"^[123]\s*", "", english))
        names.update(_ENGLISH_ALIASES.get(code, ()))
    return "|".join(sorted((re.escape(name).replace(r"\ ", r"\s+") for name in names), key=len, reverse=True))


MENTION = re.compile(rf"\b(?P<book>(?:{_ORDINAL}\s+)?(?:{_book_names()}))[\s,]+(?:chapter\s+)?(?P<chapter>{_NUM})\b", re.I)
# A declared passage, after normalize_passage: book, chapter, optional verse, optional "to" part.
# apps/review-web/passages.mjs reads the same grammar on the kickoff page; tests/fixtures/scripture-passages.json
# holds the examples both are tested against.
PASSAGE = re.compile(r"^(?P<book>.+?)\s*(?P<chapter>[0-9]+)(?::(?P<start>[0-9]+))?(?:-(?P<to>[0-9]+)(?::(?P<toverse>[0-9]+))?)?$")
PASSAGE_SEPARATORS = re.compile(r"[;\n、]+")
MAX_DECLARED_CHAPTERS = 30                                # one passage spanning more chapters than this is a typo


class AlignmentError(ValueError):
    """A reason code, never free text."""


def canonical_sha(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def implementation_sha256() -> str:
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def _number(text: str) -> int | None:
    try:
        return cuv_scripture._number(text)
    except (ValueError, KeyError, cuv_scripture.CuvError):
        return None


def _book(text: str) -> str | None:
    try:
        return cuv_scripture.normalize_book(re.sub(r"(?i)^revelations$", "Revelation", text.strip()))
    except cuv_scripture.CuvError:
        return None


def mentioned_chapters(units: list[dict]) -> list[dict]:
    """Each explicit book-and-chapter mention, in order: the unit, the book and the chapter."""
    found = []
    for unit in units:
        for match in MENTION.finditer(unit["english"]):
            book, chapter = _book(match["book"]), _number(match["chapter"])
            if book and chapter:
                found.append({"sourceUnitId": unit["sourceUnitId"], "book": book, "chapter": chapter,
                              "text": match.group(0)})
    return found


def normalize_passage(text: str) -> str:
    """One spelling for the punctuation people type: full-width forms, the dashes, 章/篇/节, 至/到."""
    text = unicodedata.normalize("NFKC", text).strip()
    text = re.sub(r"第\s*(?=[0-9])", "", text)
    # Only next to a number: 诗篇 is a book name, and a book name may hold a hyphen.
    text = re.sub(r"(?<=[0-9])\s*[章篇]\s*(?=[0-9])", ":", text)   # 21 章 9 节 -> 21:9
    text = re.sub(r"(?<=[0-9])\s*[章篇节節]", "", text)
    text = re.sub(r"(?<=[0-9])\s*[\-\u2010-\u2015\u2212~至到]\s*(?=[0-9])", "-", text)
    return re.sub(r"\s*:\s*", ":", text).strip()


def split_passages(text: str) -> list[str]:
    """The passages in one line of text: 'Rev 21:9-21; Ecc 3:11' is two."""
    return [part.strip() for part in PASSAGE_SEPARATORS.split(unicodedata.normalize("NFKC", text)) if part.strip()]


def parse_passage(text: str) -> list[dict]:
    """A declared passage as one entry per chapter it touches.

    'Revelation 21:9-21', 'REV 22' (a whole chapter), 'ECC 3:11', and the forms the title table uses:
    '启 21:9–21', '启 4–5' (chapters), '启 19:11–21:8' and '启 6–8:1' (across chapters). verseStart and
    verseEnd are null for a whole chapter; verseEnd alone is null when the passage runs on to the end
    of that chapter. Only the chapters are used for detection (they become candidate chapters); the
    verses are kept as what was declared."""
    match = PASSAGE.match(normalize_passage(text))
    book = _book(match["book"]) if match else None
    if not match or not book:
        raise AlignmentError("passage_unparsed")
    chapter, start = int(match["chapter"]), int(match["start"]) if match["start"] else None
    to, to_verse = (int(match[name]) if match[name] else None for name in ("to", "toverse"))
    declared = text.strip()
    entry = lambda number, first, last: {"book": book, "chapter": number, "verseStart": first, "verseEnd": last, "declared": declared}
    if to is None:                                          # 21 or 21:9
        ranges = [(chapter, start, start)]
    elif start is not None and to_verse is None:           # 21:9-21: the second number is a verse
        ranges = [(chapter, start, to)]
    elif to == chapter:                                     # 21:9-21:21, and the odd 21-21 and 21-21:8
        ranges = [(chapter, start if start is not None else (1 if to_verse else None), to_verse)]
    elif to > chapter:                                      # 4-5, 6-8:1, 19:11-21:8: the second number is a chapter
        ranges = [(chapter, start, None), *((number, None, None) for number in range(chapter + 1, to)),
                  (to, 1 if to_verse else None, to_verse)]
    else:
        raise AlignmentError("passage_unparsed")
    if chapter < 1 or len(ranges) > MAX_DECLARED_CHAPTERS or any(
            value is not None and value < 1 for _number, first, last in ranges for value in (first, last)) or any(
            first is not None and last is not None and last < first for _number, first, last in ranges):
        raise AlignmentError("passage_unparsed")
    return [entry(*item) for item in ranges]


def read_passages(texts: list[str]) -> dict:
    """What a list of declared passages means, without refusing: the ones understood, the ones not,
    and the chapters they name (in the Chinese book names the review pages use)."""
    understood, unparsed, chapters = [], [], []
    for text in texts:
        for part in split_passages(text):
            try:
                entries = parse_passage(part)
            except AlignmentError:
                unparsed.append(part)
                continue
            understood.append(part)
            for entry in entries:
                label = f"{BOOKS[entry['book']][1]} {entry['chapter']}"
                if label not in chapters:
                    chapters.append(label)
    return {"understood": understood, "unparsed": unparsed, "chapters": chapters}


def book_table() -> dict:
    """The book names parse_passage knows, for the kickoff page to check a typed passage the same way:
    alias key (cuv_scripture._book_key of the name) -> book code, and book code -> Chinese name."""
    return {"aliases": {**cuv_scripture.BOOK_ALIASES, "revelations": "REV"},
            "names": {code: chinese for code, (_english, chinese) in BOOKS.items()}}


class Chapter:
    """One chapter of the pinned English edition, as content-word sets per verse."""

    def __init__(self, book: str, chapter: int, rows: list[dict]):
        self.book, self.chapter = book, chapter
        self.verses = [row["verse"] for row in rows]
        self.tokens = {row["verse"]: set(coverage_lib.content_tokens(row["text"])) for row in rows}

    def window_hits(self, tokens: set[str], first: int) -> tuple[int, int]:
        """How many of `tokens` are found in the window of verses starting at index `first`, and its last index."""
        last = min(len(self.verses), first + WINDOW_VERSES) - 1
        pool = set().union(*(self.tokens[self.verses[i]] for i in range(first, last + 1)))
        return sum(1 for token in tokens if any(coverage_lib._same(token, word) for word in pool)), last


def load_chapters(edition: coverage_lib.CoverageEdition, keys: list[tuple[str, int]]) -> dict[tuple[str, int], Chapter]:
    chapters = {}
    for book, chapter in keys:
        rows = edition._chapters.get(book, {}).get(str(chapter))
        if rows:
            chapters[(book, chapter)] = Chapter(book, chapter, rows)
    return chapters


def best_window(unit_tokens: set[str], chapters: dict[tuple[str, int], Chapter]) -> dict | None:
    """The chapter window that holds most of the unit's content words, if it passes the reading-unit floor."""
    if not unit_tokens:
        return None
    best = None
    for key in sorted(chapters):
        chapter = chapters[key]
        for first in range(len(chapter.verses)):
            hits, last = chapter.window_hits(unit_tokens, first)
            candidate = (hits, -first, key)
            if best is None or candidate > best[0]:
                best = (candidate, {"chapter": key, "first": first, "last": last, "hits": hits})
    if best is None:
        return None
    info = best[1]
    precision = info["hits"] / len(unit_tokens)
    if info["hits"] < UNIT_HITS_MIN or precision < UNIT_PRECISION_MIN:
        return None
    info["precision"] = round(precision, 4)
    return info


def label_words(tokens: list[str | None], chapter: Chapter, verses: list[int]) -> list[int]:
    """A verse index for every word, never decreasing, that matches as many content words as possible.

    Ties keep the current verse, so a boundary moves to the first word the next verse explains."""
    count = len(verses)
    score = [[1 if token and any(coverage_lib._same(token, word) for word in chapter.tokens[verse]) else 0
              for verse in verses] for token in tokens]
    best = [[0] * count for _ in tokens]
    back = [[0] * count for _ in tokens]
    best[0] = list(score[0])
    for i in range(1, len(tokens)):
        running, arg = -1, 0
        for k in range(count):
            if best[i - 1][k] > running:
                running, arg = best[i - 1][k], k
            # Staying in verse k wins a tie with an earlier verse.
            origin = k if best[i - 1][k] == running else arg
            best[i][k] = running + score[i][k]
            back[i][k] = origin
    k = max(range(count), key=lambda j: (best[-1][j], j))
    labels = [0] * len(tokens)
    for i in range(len(tokens) - 1, -1, -1):
        labels[i] = k
        k = back[i][k]
    return labels


def _token(word: str) -> str | None:
    tokens = coverage_lib.content_tokens(word)
    return tokens[0] if tokens else None


def _boundary(words: list[dict], last_prev: int, first_next: int) -> int:
    """Where the next verse starts after `last_prev`: a unit start, else after punctuation, else at `first_next`.

    Both ends are words only one of the two verses explains, so a word they share ("God" closing
    one verse and opening the next) cannot pull the boundary inside a unit."""
    for index in range(last_prev + 1, first_next + 1):
        if words[index]["unitStart"]:
            return index
    for index in range(last_prev + 1, first_next + 1):
        if re.search(r"[.;:!?,”\"]$", words[index - 1]["text"]):
            return index
    return first_next


def _exclusive(words: list[dict], indices: list[int], chapter: "Chapter", other: int) -> list[int]:
    """The matched words that verse `other` does not also explain; all of them when none is exclusive."""
    own = [i for i in indices if not any(coverage_lib._same(words[i]["token"], t) for t in chapter.tokens[other])]
    return own or indices


def align_span(units: list[dict], chapter: Chapter, verse_lo: int, verse_hi: int,
               edition: coverage_lib.CoverageEdition, *, strong: bool = False) -> dict | None:
    """Verse-level times and unit mapping for one run of reading units."""
    words = []
    for unit in units:
        for position, word in enumerate(unit["words"]):
            words.append({"text": word["text"], "start": word["start"], "end": word["end"],
                          "unit": unit["sourceUnitId"], "position": position, "unitStart": position == 0,
                          "token": _token(word["text"])})
    if not words:
        return None
    verses = [v for v in chapter.verses if verse_lo <= v <= verse_hi]
    labels = label_words([word["token"] for word in words], chapter, verses)
    matched = {k: [i for i, label in enumerate(labels) if label == k and words[i]["token"]
                   and any(coverage_lib._same(words[i]["token"], t) for t in chapter.tokens[verses[k]])]
               for k in range(len(verses))}
    heard = [k for k in range(len(verses)) if matched[k]]
    if not heard:
        return None
    # Edge verses the speaker did not read leave the span; verses inside it stay and are reported.
    first_k, last_k = heard[0], heard[-1]
    starts = {first_k: 0}
    previous = first_k
    for k in heard[1:]:
        last_prev = _exclusive(words, matched[previous], chapter, verses[k])[-1]
        first_next = _exclusive(words, matched[k], chapter, verses[previous])[0]
        if first_next <= last_prev:           # the two verses interleave: fall back to the plain matches
            last_prev, first_next = matched[previous][-1], max(matched[k][0], matched[previous][-1] + 1)
        starts[k] = _boundary(words, last_prev, min(first_next, len(words) - 1))
        previous = k
    rows = []
    for position, k in enumerate(heard):
        begin = starts[k]
        finish = (starts[heard[position + 1]] if position + 1 < len(heard) else len(words)) - 1
        spoken = " ".join(w["text"] for w in words[begin:finish + 1])
        reference = cuv_scripture.Reference(chapter.book, chapter.chapter, verses[k])
        measure = coverage_lib.coverage(edition, reference, spoken)
        unit_ids = []
        for word in words[begin:finish + 1]:
            if word["unit"] not in unit_ids:
                unit_ids.append(word["unit"])
        rows.append({"verse": verses[k], "startSeconds": words[begin]["start"], "endSeconds": words[finish]["end"],
                     "sourceUnitIds": unit_ids, "startWord": words[begin]["position"], "endWord": words[finish]["position"],
                     "startsInsideUnit": not words[begin]["unitStart"],
                     "endsInsideUnit": finish + 1 < len(words) and not words[finish + 1]["unitStart"],
                     "spokenEnglish": spoken, "verseCoverage": measure["verseCoverage"],
                     "lengthRatio": measure["lengthRatio"], "wholeVerse": measure["wholeVerse"],
                     # A fragment trivially misses the verse's negations; only a whole reading is checked for them.
                     "negationMismatch": measure["wholeByMeasure"] and measure["negationMismatch"]})
    while len(rows) > 1 and rows[0]["verseCoverage"] < EDGE_VERSE_COVERAGE_MIN:
        rows.pop(0)
    while len(rows) > 1 and rows[-1]["verseCoverage"] < EDGE_VERSE_COVERAGE_MIN:
        rows.pop()
    if max(row["verseCoverage"] for row in rows) < SPAN_VERSE_COVERAGE_MIN and not strong:
        return None
    skipped = [v for v in verses if rows[0]["verse"] < v < rows[-1]["verse"] and v not in {r["verse"] for r in rows}]
    return {"verses": rows, "skippedVerses": skipped,
            "matched": sum(len(matched[k]) for k in heard),
            "contentWords": sum(1 for word in words if word["token"])}


def recut(rows: list[dict]) -> dict:
    """The English-table edits that give every verse of the span its own unit (l1_anchor.py revise).

    The reviewer chose (2026-11-29) to re-cut the English table at verse boundaries once a reading
    is confirmed, so the downstream sentence-first route keeps one unit per sentence. Words are
    only regrouped, never changed. A piece made by a cut is named `<unit>.2`, `<unit>.3`, ...; a
    verse that runs over several units merges their first pieces into the piece before them."""
    cuts: dict[str, set[int]] = {}
    for position, row in enumerate(rows):
        if row["startsInsideUnit"]:
            cuts.setdefault(row["sourceUnitIds"][0], set()).add(row["startWord"])
        if position == len(rows) - 1 and row["endsInsideUnit"]:
            cuts.setdefault(row["sourceUnitIds"][-1], set()).add(row["endWord"] + 1)
    merges = [unit_id for row in rows for unit_id in row["sourceUnitIds"][1:]]
    split = [{"sourceUnitId": unit_id, "word": word} for unit_id in cuts for word in sorted(cuts[unit_id])]
    return {"needed": bool(split or merges), "splitBefore": split, "mergeWithPrevious": merges}


def detect(manifest: dict, *, passages: list[str] = (), edition: coverage_lib.CoverageEdition | None = None) -> dict:
    edition = edition or coverage_lib.CoverageEdition.from_path()
    units = manifest["sourceUnits"]
    declared = [entry for text in passages for part in split_passages(text) for entry in parse_passage(part)]
    mentions = mentioned_chapters(units)
    keys: list[tuple[str, int]] = []
    for item in [*declared, *mentions]:
        for chapter in (item["chapter"], item["chapter"] + 1):
            if (item["book"], chapter) not in keys:
                keys.append((item["book"], chapter))
    chapters = load_chapters(edition, keys)

    windows = [best_window(set(coverage_lib.content_tokens(unit["english"])), chapters) for unit in units]
    runs: list[list[int]] = []
    for index, window in enumerate(windows):
        if window is None:
            continue
        if runs and runs[-1][-1] == index - 1 and windows[runs[-1][-1]]["chapter"] == window["chapter"]:
            runs[-1].append(index)
        else:
            runs.append([index])

    spans = []
    for run in runs:
        chapter = chapters[windows[run[0]]["chapter"]]
        lo = min(chapter.verses[windows[i]["first"]] for i in run)
        hi = max(chapter.verses[windows[i]["last"]] for i in run)
        # A short fragment never reaches the whole-verse floor; a run whose every unit is almost
        # entirely verse words is still kept, as a partial quote the English review can see.
        strong = all(windows[i]["precision"] >= STRONG_UNIT_PRECISION and windows[i]["hits"] >= STRONG_UNIT_HITS
                     for i in run)
        aligned = align_span([units[i] for i in run], chapter, lo, hi, edition, strong=strong)
        if aligned is None:
            continue
        rows = aligned["verses"]
        unit_ids = [unit_id for row in rows for unit_id in row["sourceUnitIds"]]
        unit_ids = list(dict.fromkeys(unit_ids))
        whole = all(row["wholeVerse"] for row in rows)
        reasons = []
        if not whole:
            reasons.append("verse_not_read_whole")
        if aligned["skippedVerses"]:
            reasons.append("verse_skipped_inside_span")
        if any(len(row["sourceUnitIds"]) > 1 for row in rows):
            reasons.append("verse_across_units")
        if any(row["startsInsideUnit"] or row["endsInsideUnit"] for row in rows):
            reasons.append("verse_boundary_inside_unit")
        if any(row["negationMismatch"] for row in rows):
            reasons.append("negation_mismatch")
        reference = {"book": chapter.book, "chapter": chapter.chapter,
                     "verseStart": rows[0]["verse"], "verseEnd": rows[-1]["verse"]}
        ref = cuv_scripture.Reference(chapter.book, chapter.chapter, rows[0]["verse"], rows[-1]["verse"])
        spans.append({
            "spanId": f"s{len(spans) + 1:02d}",
            "kind": "direct_quote" if whole and not aligned["skippedVerses"] else "partial_quote",
            "reference": reference, "canonicalRef": ref.canonical_ref, "displayRef": ref.display_ref,
            "sourceUnitIds": unit_ids,
            "startSeconds": rows[0]["startSeconds"], "endSeconds": rows[-1]["endSeconds"],
            "verses": rows, "skippedVerses": aligned["skippedVerses"],
            "recut": recut(rows),
            "evidence": {"method": "content_word_alignment", "matched": aligned["matched"],
                         "contentWords": aligned["contentWords"],
                         "unitPrecision": [windows[i]["precision"] for i in run],
                         "thresholds": {"unitPrecisionMin": UNIT_PRECISION_MIN, "unitHitsMin": UNIT_HITS_MIN,
                                        "windowVerses": WINDOW_VERSES, "edgeVerseCoverageMin": EDGE_VERSE_COVERAGE_MIN,
                                        "verseCoverageMin": coverage_lib.WHOLE_VERSE_COVERAGE_MIN,
                                        "lengthRatioMin": coverage_lib.WHOLE_VERSE_LENGTH_MIN,
                                        "lengthRatioMax": coverage_lib.WHOLE_VERSE_LENGTH_MAX}},
            "decision": {"status": "pending" if reasons else "proposed", "by": "machine", "humanApproval": False,
                         "reasons": reasons}})

    return {
        "schemaVersion": SCHEMA,
        "implementation": {"script": "experiments/sentence-first-agent/l1_scripture.py", "version": VERSION,
                           "sha256": implementation_sha256()},
        "anchorManifestJsonSha256": canonical_sha(manifest),
        "sourceMediaSha256": (manifest.get("input") or {}).get("mediaSha256"),
        "editions": {"eng-web": {"role": "boundary_reference_only", "contentSha256": coverage_lib.LIBRARY_CONTENT_SHA256,
                                 "license": coverage_lib.LICENSE,
                                 "purpose": "not published; only used to find verse boundaries"}},
        "declaredPassages": declared,
        "mentions": mentions,
        "candidateChapters": [f"{book} {chapter}" for book, chapter in keys if (book, chapter) in chapters],
        "humanApproval": False,
        "spans": spans,
        "summary": {"spans": len(spans), "pending": sum(1 for s in spans if s["decision"]["status"] == "pending"),
                    "directQuotes": sum(1 for s in spans if s["kind"] == "direct_quote"),
                    "units": sum(len(s["sourceUnitIds"]) for s in spans)},
    }


def encode(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--manifest", type=Path, required=True, help="anchor-manifest.json of the English table")
    parser.add_argument("--passage", action="append", default=[],
                        help="a declared reading, e.g. 'Revelation 21:9-21', 'REV 22' or '启 19:11–21:8'; may repeat")
    parser.add_argument("--out", type=Path, required=True, help="scripture.json to write")
    args = parser.parse_args(argv)
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    try:
        result = detect(manifest, passages=args.passage)
    except AlignmentError as exc:
        print(json.dumps({"status": "refused", "code": str(exc)}))
        return 2
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(encode(result))
    print(json.dumps({"status": "written", "out": str(args.out), **result["summary"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
