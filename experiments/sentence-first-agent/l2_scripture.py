#!/usr/bin/env python3
"""Layer 2 scripture replacement for one locale: confirmed whole-verse readings use the pinned edition.

    scripture.json (l1_scripture.py) + span review receipt + one locale's run
      -> scripture-<locale>.json (sermon-scripture-locale-application-v1)
      -> optionally a review.json whose revisions carry the pinned verses (--review-out)

Design: docs/design/l1-scripture-alignment.zh.md, section 3.3. Runs after the translation and its
audit, before build_speech.py: build_speech applies review.json revisions to translations.jsonl and
writes speech.jsonl from them, so subtitles, body text and dubbing all read the same verse text.

Rules (each refusal is a code on the span, never a silent rewrite):

- only a span the English review confirmed is replaced (`skipped_unconfirmed`); a reviewer who
  changed the verse range must re-run l1_scripture.py with that range first
  (`skipped_reference_changed`);
- a sentence is replaced only when every verse it holds lies wholly inside it. A verse that was
  not read in full is never padded with unread text: its complete-verse sentences are replaced
  and the sentences that only hold a fragment stay as the speaker said (2026-11-30 decision). A
  span with no such sentence is `skipped_partial` and keeps the speaker's words entirely;
- only a locale with a pinned, verified edition is replaced. zh-Hans uses CUV
  (data/scripture/cmn-cu89s.json, public domain). ko and es use the editions the repository
  already registers in scripts/scripture_editions.py (NKRV-1998, RVR60-1960): hash-pinned files
  kept outside Git in artifacts/scripture-downloads/. An edition is used when its registry status
  is `verified_pinned_source`, or when config/scripture-edition-use.json carries the owner's
  authorization for it (2026-11-29: both); the registry status is recorded either way and is not
  relabelled. Otherwise its spans are `skipped_edition_not_verified`; a usable edition whose file
  is absent or changed is `skipped_edition_unavailable`. Any other locale is
  `skipped_no_edition`;
- a whole verse split by the transcription across sentences is re-cut in the English table
  (`skipped_verse_across_units` here until that re-cut has run), never patched here;
- the text written is the pinned edition's verse text, checked equal character for character
  (`skipped_edition_missing_verse` when the edition merges or lacks a verse).

This is a machine step: the application records humanApproval=false. The language review and the
full-track listen remain the human evidence for the replaced sentences.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import cuv_scripture  # noqa: E402
from scripts import scripture_editions  # noqa: E402

SCHEMA = "sermon-scripture-locale-application-v1"
ALIGNMENT_SCHEMA = "sermon-scripture-alignment-v1"
REVIEW_SCHEMA = "sermon-scripture-span-review-v1"
VERSION = "2026-11-30-v1"
# The edition each locale uses. CUV is in Git and verified against its source archive. The ko and
# es editions are the ones scripts/scripture_editions.py registers: the same registry, status and
# hash check the Layer 2 adjudication gate uses, so the two scripture paths cannot disagree.
CUV = {"id": cuv_scripture.EDITION_ID, "name": "新标点和合本（简体，神版）", "license": "Public Domain",
       "contentSha256": cuv_scripture.LIBRARY_CONTENT_SHA256, "verification": scripture_editions.VERIFIED}
REGISTERED = {"ko": "NKRV-1998", "es": "RVR60-1960"}
# The owner's authorization to use a registered edition before its publisher comparison is recorded.
# It never relabels the edition: the registry status is written into every application as it is.
USE_AUTHORIZATIONS = ROOT / "config" / "scripture-edition-use.json"


def use_authorization(edition_id: str, locale: str, path: Path | None = None) -> dict | None:
    try:
        data = json.loads(Path(path or USE_AUTHORIZATIONS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    entry = (data.get("editions") or {}).get(edition_id)
    if (data.get("schemaVersion") != "scripture-edition-use-v1" or not isinstance(entry, dict)
            or entry.get("locale") != locale or entry.get("use") != "whole_verse_replacement"
            or not all(str(entry.get(key) or "").strip() for key in ("authorizedBy", "authorizedAt", "basis"))):
        return None
    return {key: entry[key] for key in ("use", "authorizedBy", "authorizedAt", "basis")}


def edition_for(locale: str, authorizations: Path | None = None) -> dict | None:
    """The locale's edition record, with its verification status as the registry states it now."""
    if locale == "zh-Hans":
        return {**CUV, "useAuthorization": None}
    edition_id = REGISTERED.get(locale)
    if edition_id is None:
        return None
    spec = scripture_editions.EDITIONS[edition_id]
    return {"id": edition_id, "name": edition_id, "license": "not in Git; citation use recorded in config/target-language-policies",
            "contentSha256": spec["sha256"], "verification": spec["verification"],
            "useAuthorization": use_authorization(edition_id, locale, authorizations)}


def load_library(locale: str, directory: Path | None = None):
    """The verified verse library: CUV from Git, or a registered edition after its file's hash check."""
    if locale == "zh-Hans":
        return cuv_scripture.CuvLibrary.from_path()
    return scripture_editions.load(REGISTERED[locale], **({"directory": directory} if directory else {}))


# CUV marks words supplied by the translators with brackets ("[圣]灵"); the subtitle keeps them,
# the voice reads the word without them.
BRACKETED = re.compile(r"\[([^\[\]]+)\]")


class ApplicationError(ValueError):
    """A reason code, never free text."""


def canonical_sha(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def text_sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def pinned_sentences(run: Path) -> dict[str, str]:
    """Sentence id -> pinned verse text for every applied replacement in a run (scripture-<locale>.json).

    Later rewrites must leave these sentences alone: colloquial and condensing rewrites, the lag
    trim and the track-review repair all skip or refuse them, so the dub keeps the edition's words."""
    pinned: dict[str, str] = {}
    for path in sorted(Path(run).glob("scripture-*.json")):
        try:
            application = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if application.get("schemaVersion") != SCHEMA:
            continue
        for span in application.get("spans") or []:
            if span.get("status") == "applied":
                pinned.update({unit["sentenceId"]: unit["text"] for unit in span["units"]})
    return pinned


def spoken_forms_for(run: Path) -> dict[str, str]:
    """The reading forms the pinned verses need (CUV's bracketed supplied words, read without brackets)."""
    return {match.group(0): match.group(1) for text in pinned_sentences(run).values() for match in BRACKETED.finditer(text)}


def check_review(review: dict | None, alignment: dict) -> dict[str, dict]:
    """The reviewer's span decisions by spanId, after checking the receipt is bound to this scripture.json."""
    if review is None:
        return {}
    if review.get("schemaVersion") != REVIEW_SCHEMA:
        raise ApplicationError("review_schema")
    if review.get("scriptureJsonSha256") != canonical_sha(alignment):
        raise ApplicationError("review_binding_changed")
    if review.get("humanApproval") is not True or not str(review.get("reviewedBy") or "").strip():
        raise ApplicationError("review_not_human")
    known = {span["spanId"] for span in alignment["spans"]}
    decisions = {}
    for item in review.get("spans") or []:
        if item.get("spanId") not in known or item["spanId"] in decisions:
            raise ApplicationError("review_span_unknown_or_repeated")
        decisions[item["spanId"]] = item
    return decisions


def unit_plan(span: dict) -> dict[str, dict]:
    """Per sentence: the whole verses it can carry, or the reason it stays as spoken.

    A verse not read in full is never padded out. It blocks only the sentences that hold a
    fragment of it; a sentence that holds another verse whole is still replaced (2026-11-30
    decision: replace the sentences that correspond, and keep the speaker's words for the rest)."""
    plan: dict[str, dict] = {}
    for verse in span["verses"]:
        units = verse["sourceUnitIds"]
        whole = (bool(verse.get("wholeVerse")) and len(units) == 1
                 and not verse["startsInsideUnit"] and not verse["endsInsideUnit"])
        for unit_id in units:
            entry = plan.setdefault(unit_id, {"verses": [], "reason": None})
            if whole:
                entry["verses"].append(verse["verse"])
            else:
                entry["reason"] = entry["reason"] or ("skipped_verse_across_units"
                                                      if len(units) > 1 or verse["startsInsideUnit"] or verse["endsInsideUnit"]
                                                      else "skipped_partial")
    for entry in plan.values():
        numbers = entry["verses"]
        if entry["reason"] is None and numbers != list(range(numbers[0], numbers[-1] + 1)):
            entry["reason"] = "skipped_verse_across_units"
    return plan


def apply(alignment: dict, *, locale: str, sentences: list[dict], translations: list[dict],
          review: dict | None, library=None, editions_directory: Path | None = None,
          authorizations: Path | None = None) -> dict:
    if alignment.get("schemaVersion") != ALIGNMENT_SCHEMA:
        raise ApplicationError("alignment_schema")
    decisions = check_review(review, alignment)
    by_unit = {row["sourceUnitId"]: row["id"] for row in sentences if row.get("sourceUnitId")}
    targets = {row["id"]: row for row in translations}
    edition = edition_for(locale, authorizations)
    # Usable when the registry says verified, or when the owner authorized its use as it stands.
    verified = bool(edition) and (edition["verification"] == scripture_editions.VERIFIED or bool(edition["useAuthorization"]))
    unavailable = False
    if verified and library is None:
        try:
            library = load_library(locale, editions_directory)
        except cuv_scripture.CuvError:                      # file absent or its hash differs from the registry
            unavailable = True
    out_spans, replaced = [], []
    for span in alignment["spans"]:
        record = {"spanId": span["spanId"], "reference": span["reference"], "canonicalRef": span["canonicalRef"],
                  "sourceUnitIds": span["sourceUnitIds"], "units": []}
        decision = decisions.get(span["spanId"]) or {}
        kind = decision.get("kind") or span["kind"]
        if edition is None:
            record["status"] = "skipped_no_edition"
        elif not verified:
            record["status"] = "skipped_edition_not_verified"
        elif unavailable:
            record["status"] = "skipped_edition_unavailable"
        elif decision.get("decision") != "confirmed":
            record["status"] = "skipped_unconfirmed"
        elif kind not in ("direct_quote", "partial_quote"):      # only the two kinds the marker produces
            record["status"] = "skipped_partial"
        elif decision.get("reference") not in (None, span["reference"]):
            record["status"] = "skipped_reference_changed"
        else:
            plan = unit_plan(span)
            units, kept = [], []
            for unit_id in span["sourceUnitIds"]:
                sentence_id = by_unit.get(unit_id)
                entry = plan.get(unit_id) or {}
                if sentence_id is None or sentence_id not in targets:
                    kept.append({"sourceUnitId": unit_id, "reason": "skipped_unit_not_in_run"})
                    continue
                numbers = entry.get("verses") or []
                if entry.get("reason") or not numbers:
                    kept.append({"sourceUnitId": unit_id, "reason": entry.get("reason") or "skipped_partial"})
                    continue
                ref = cuv_scripture.Reference(span["reference"]["book"], span["reference"]["chapter"], numbers[0], numbers[-1])
                try:
                    looked = library.lookup(ref)
                    text = looked.get("fullText", looked["text"])
                    found = library.verify_text(ref, text)      # exact, character for character
                except cuv_scripture.CuvError:
                    kept.append({"sourceUnitId": unit_id, "reason": "skipped_edition_missing_verse"})
                    continue
                before = targets[sentence_id]["target"]
                units.append({"sourceUnitId": unit_id, "sentenceId": sentence_id, "verseStart": numbers[0],
                              "verseEnd": numbers[-1], "canonicalRef": found["canonicalRef"], "text": text,
                              "textSha256": text_sha(text), "spokenText": BRACKETED.sub(r"\1", text),
                              "targetBefore": before, "targetBeforeSha256": text_sha(before)})
            record["kept"] = kept
            if units:
                record["status"], record["units"] = "applied", units
                replaced.extend(units)
            else:
                reasons = [item["reason"] for item in kept]
                blocked = next((r for r in reasons if r in ("skipped_edition_missing_verse", "skipped_unit_not_in_run")), None)
                record["status"] = blocked or ("skipped_partial" if span.get("kind") != "direct_quote"
                                               else "skipped_verse_across_units")
        out_spans.append(record)
    applied = [span for span in out_spans if span["status"] == "applied"]
    status = ("skipped_no_edition" if edition is None else "skipped_edition_not_verified" if not verified
              else "skipped_edition_unavailable" if unavailable else "applied" if applied
              else "nothing_to_apply" if not out_spans else "skipped")
    return {
        "schemaVersion": SCHEMA,
        "implementation": {"script": "experiments/sentence-first-agent/l2_scripture.py", "version": VERSION,
                           "sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()},
        "locale": locale,
        "edition": dict(edition) if edition else None,
        "bindings": {"scriptureJsonSha256": canonical_sha(alignment),
                     "spanReviewSha256": canonical_sha(review) if review is not None else None,
                     "translationsSha256": canonical_sha(translations),
                     "replacedTextSha256": canonical_sha([[u["sentenceId"], u["text"]] for u in replaced])},
        "humanApproval": False,
        "status": status,
        "spans": out_spans,
        "summary": {"spans": len(out_spans), "applied": len(applied), "sentencesReplaced": len(replaced),
                    "sentencesKept": sum(len(span.get("kept") or []) for span in out_spans)},
    }


def review_with_verses(review_json: dict, application: dict) -> dict:
    """review.json with a revision per replaced sentence, so build_speech.py writes the verse text."""
    updated = json.loads(json.dumps(review_json))
    revisions = updated.setdefault("revisions", {})
    spoken = updated.setdefault("spokenForms", {})
    for span in application["spans"]:
        for unit in span["units"]:
            earlier = revisions.get(unit["sentenceId"], {}).get("note")
            note = f"scripture: {application['edition']['id']} {unit['canonicalRef']}" + (f"; replaces: {earlier}" if earlier else "")
            revisions[unit["sentenceId"]] = {"target": unit["text"], "note": note}
            for match in BRACKETED.finditer(unit["text"]):
                spoken.setdefault(match.group(0), match.group(1))
    return updated


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--alignment", type=Path, required=True, help="scripture.json from l1_scripture.py")
    parser.add_argument("--span-review", type=Path, help="sermon-scripture-span-review-v1 receipt; without it nothing is replaced")
    parser.add_argument("--run", type=Path, required=True, help="the locale's run directory (sentences.jsonl, translations.jsonl)")
    parser.add_argument("--locale", required=True)
    parser.add_argument("--out", type=Path, required=True, help="scripture-<locale>.json to write")
    parser.add_argument("--review", type=Path, help="the run's review.json, read for --review-out")
    parser.add_argument("--review-out", type=Path, help="write review.json with the verse revisions here (may equal --review)")
    args = parser.parse_args(argv)
    alignment = json.loads(args.alignment.read_text(encoding="utf-8"))
    review = json.loads(args.span_review.read_text(encoding="utf-8")) if args.span_review else None
    try:
        result = apply(alignment, locale=args.locale, sentences=rows(args.run / "sentences.jsonl"),
                       translations=rows(args.run / "translations.jsonl"), review=review)
    except ApplicationError as exc:
        print(json.dumps({"status": "refused", "code": str(exc)}))
        return 2
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    if args.review_out:
        if not args.review:
            parser.error("--review-out needs --review")
        updated = review_with_verses(json.loads(args.review.read_text(encoding="utf-8")), result)
        args.review_out.write_text(json.dumps(updated, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"status": result["status"], "out": str(args.out), **result["summary"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
