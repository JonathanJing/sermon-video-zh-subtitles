"""Layer 1 scripture spans (l1_scripture.py) and the Layer 2 pinned-verse replacement (l2_scripture.py).

The sermon lines are written for this test: they read Revelation 21:9-11 in a wording that is
neither the World English Bible nor any other published translation, so the alignment is tested
across translations the way a real reading is.
"""
import json
from pathlib import Path
import sys

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments" / "sentence-first-agent"))
import l1_anchor  # noqa: E402
import l1_scripture  # noqa: E402
import l2_scripture  # noqa: E402
from scripts import cuv_scripture  # noqa: E402

READING = [
    "Good morning, church.",
    "This morning we are in Revelation chapter 21, starting in verse 9.",
    "Then one of the seven angels who held the seven bowls full of the seven last plagues came and spoke to me,",
    "Come, I will show you the bride, the wife of the Lamb.",
    "He then carried me away in the Spirit to a great and high mountain and showed me the holy city Jerusalem, coming down out of heaven from God.",
    "It shone with the glory of God, and her radiance was like a precious jewel, like jasper, clear as crystal.",
    "Isn't that a picture of hope?",
    "Our cities are noisy and broken, and we long for something better.",
    "Solomon put it this way in Ecclesiastes 3:11.",
    "He has made everything beautiful in its time.",
    "So hold on to that this week.",
]


def schema(name):
    return json.loads((ROOT / "schemas" / f"{name}.schema.json").read_text(encoding="utf-8"))


def manifest(sentences=READING):
    t, units = 1.0, []
    for index, sentence in enumerate(sentences):
        words = []
        for token in sentence.split():
            words.append({"text": token, "start": round(t, 2), "end": round(t + 0.3, 2)})
            t += 0.4
        units.append({"sourceUnitId": f"u{index + 1:04d}", "english": sentence, "start": words[0]["start"],
                      "end": words[-1]["end"], "boundary": {"pauseAfterSeconds": 0.5, "clauseComplete": True}, "words": words})
        t += 0.5
    return {"schemaVersion": "sermon-sentence-anchor-manifest-v2", "input": {"mediaSha256": "ab" * 32},
            "counts": {"sourceUnits": len(units), "sourceWords": sum(len(u["words"]) for u in units)}, "sourceUnits": units}


def merged(sentences, first, second):
    """The table after the reviewer merged unit `first` and `second` (1-based) at a verse boundary."""
    out = list(sentences)
    out[first - 1] = out[first - 1] + " " + out.pop(second - 1)
    return out


def test_a_reading_is_found_aligned_to_verses_and_flagged_where_a_verse_spans_two_sentences():
    result = l1_scripture.detect(manifest())
    jsonschema.validate(result, schema("sermon-scripture-alignment-v1"))
    assert result["humanApproval"] is False and result["candidateChapters"][:2] == ["REV 21", "REV 22"]
    reading = result["spans"][0]
    assert reading["canonicalRef"] == "REV 21:9-11" and reading["kind"] == "direct_quote"
    assert reading["sourceUnitIds"] == ["u0003", "u0004", "u0005", "u0006"]
    assert [(v["verse"], v["sourceUnitIds"]) for v in reading["verses"]] == [
        (9, ["u0003", "u0004"]), (10, ["u0005"]), (11, ["u0006"])]
    # Verse times are the first and last word of the verse's own words.
    units = {u["sourceUnitId"]: u for u in manifest()["sourceUnits"]}
    assert reading["verses"][0]["startSeconds"] == units["u0003"]["start"]
    assert reading["verses"][0]["endSeconds"] == units["u0004"]["end"]
    assert reading["verses"][2]["startSeconds"] == units["u0006"]["start"]
    # A word both verses share ("God" ends verse 10 and opens verse 11) does not pull the boundary inside a unit.
    assert not reading["verses"][1]["endsInsideUnit"] and not reading["verses"][2]["startsInsideUnit"]
    assert reading["decision"] == {"status": "pending", "by": "machine", "humanApproval": False,
                                   "reasons": ["verse_across_units"]}


def test_a_fragment_is_a_partial_quote_and_commentary_is_not_scripture():
    spans = l1_scripture.detect(manifest())["spans"]
    assert [s["canonicalRef"] for s in spans] == ["REV 21:9-11", "ECC 3:11"]
    fragment = spans[1]
    assert fragment["kind"] == "partial_quote" and fragment["sourceUnitIds"] == ["u0010"]
    assert fragment["decision"]["reasons"] == ["verse_not_read_whole"]
    marked = {unit for span in spans for unit in span["sourceUnitIds"]}
    assert not marked & {"u0001", "u0002", "u0007", "u0008", "u0009", "u0011"}


def test_no_mention_and_no_declared_passage_means_no_span():
    plain = [s for s in READING if "Revelation" not in s and "Ecclesiastes" not in s]
    assert l1_scripture.detect(manifest(plain))["spans"] == []
    declared = l1_scripture.detect(manifest(plain), passages=["Revelation 21:9-21"])
    assert declared["declaredPassages"][0]["book"] == "REV" and declared["spans"][0]["canonicalRef"] == "REV 21:9-11"


def test_declared_passages_are_read_in_the_title_tables_spelling_and_across_chapters():
    """The same table is read by the kickoff page (tests/review-web-passages.test.mjs)."""
    table = json.loads((ROOT / "tests" / "fixtures" / "scripture-passages.json").read_text(encoding="utf-8"))
    for row in table["understood"]:
        entries = l1_scripture.parse_passage(row["text"])
        assert [[e["book"], e["chapter"], e["verseStart"], e["verseEnd"]] for e in entries] == row["chapters"], row["text"]
        assert all(e["declared"] == row["text"] for e in entries)
    for text in table["unparsed"]:
        with pytest.raises(l1_scripture.AlignmentError, match="passage_unparsed"):
            l1_scripture.parse_passage(text)
    for row in table["split"]:
        assert l1_scripture.split_passages(row["text"]) == row["parts"], row["text"]
    read = l1_scripture.read_passages(["启 19:11–21:8；传 3:11", "the passage about the city"])
    assert read == {"understood": ["启 19:11–21:8", "传 3:11"], "unparsed": ["the passage about the city"],
                    "chapters": ["启示录 19", "启示录 20", "启示录 21", "传道书 3"]}


def test_a_passage_across_chapters_makes_every_chapter_a_candidate():
    plain = [s for s in READING if "Revelation" not in s and "Ecclesiastes" not in s]
    found = l1_scripture.detect(manifest(plain), passages=["启 19:11–21:8"])
    jsonschema.validate(found, schema("sermon-scripture-alignment-v1"))
    assert found["candidateChapters"] == ["REV 19", "REV 20", "REV 21", "REV 22"]
    assert [(p["chapter"], p["verseStart"], p["verseEnd"]) for p in found["declaredPassages"]] == [(19, 11, None), (20, None, None), (21, 1, 8)]
    assert {p["declared"] for p in found["declaredPassages"]} == {"启 19:11–21:8"}
    assert found["spans"][0]["canonicalRef"] == "REV 21:9-11", "the reading is found although the speaker never names the chapter"
    two = l1_scripture.detect(manifest(plain), passages=["启 19:11–21:8；传 3:11"])
    assert [span["canonicalRef"] for span in two["spans"]] == ["REV 21:9-11", "ECC 3:11"]


def test_the_english_text_and_times_are_untouched_and_a_rerun_writes_the_same_bytes(tmp_path):
    source = manifest()
    path = tmp_path / "anchor-manifest.json"
    path.write_text(json.dumps(source), encoding="utf-8")
    before = path.read_bytes()
    for name in ("a.json", "b.json"):
        assert l1_scripture.main(["--manifest", str(path), "--out", str(tmp_path / name)]) == 0
    assert path.read_bytes() == before
    assert (tmp_path / "a.json").read_bytes() == (tmp_path / "b.json").read_bytes()
    written = json.loads((tmp_path / "a.json").read_text(encoding="utf-8"))
    assert written["anchorManifestJsonSha256"] == l1_scripture.canonical_sha(source)


def test_an_unparsed_passage_is_refused_with_a_code(tmp_path, capsys):
    path = tmp_path / "m.json"
    path.write_text(json.dumps(manifest()), encoding="utf-8")
    assert l1_scripture.main(["--manifest", str(path), "--passage", "Hezekiah 4", "--out", str(tmp_path / "s.json")]) == 2
    assert json.loads(capsys.readouterr().out)["code"] == "passage_unparsed"


def test_the_recut_gives_each_verse_its_own_unit_and_keeps_every_word():
    # 21:9 runs over two sentences, and 21:10 and 21:11 are read in one breath.
    sentences = merged(READING, 5, 6)
    candidate = manifest(sentences)
    reading = l1_scripture.detect(candidate)["spans"][0]
    assert reading["decision"]["reasons"] == ["verse_across_units", "verse_boundary_inside_unit"]
    cut = reading["recut"]
    assert cut["needed"] and cut["mergeWithPrevious"] == ["u0004"]
    assert [item["sourceUnitId"] for item in cut["splitBefore"]] == ["u0005"]
    revised, record = l1_anchor.revise_manifest(candidate, {k: cut[k] for k in ("splitBefore", "mergeWithPrevious")})
    assert record["splits"][0]["pieces"] == ["u0005", "u0005.2"]
    words = lambda m: [(w["text"], w["start"], w["end"]) for u in m["sourceUnits"] for w in u["words"]]
    assert words(revised) == words(candidate), "the re-cut only regroups words"
    assert len(revised["sourceUnits"]) == len(candidate["sourceUnits"])     # one merge, one split
    again = l1_scripture.detect(revised)["spans"][0]
    assert again["canonicalRef"] == "REV 21:9-11" and again["decision"]["status"] == "proposed"
    assert [v["sourceUnitIds"] for v in again["verses"]] == [["u0003"], ["u0004"], ["u0005"]] and not again["recut"]["needed"]


def test_a_unit_whose_text_does_not_match_its_words_is_not_cut():
    candidate = manifest(merged(READING, 5, 6))
    candidate["sourceUnits"][4]["english"] += " (sic)"
    with pytest.raises(SystemExit, match="one token per word"):
        l1_anchor.revise_manifest(candidate, {"splitBefore": [{"sourceUnitId": "u0005", "word": 3}]})


# ---------------------------------------------------------------- Layer 2

def run_files(sentences):
    """sentences.jsonl and translations.jsonl of a zh-Hans run made from the English table."""
    rows = [{"id": f"s{i + 1:04d}", "english": text, "sourceUnitId": f"u{i + 1:04d}"} for i, text in enumerate(sentences)]
    translations = [{"id": row["id"], "locale": "zh-Hans", "target": f"译文{i + 1}", "reviewNote": "pass"}
                    for i, row in enumerate(rows)]
    return rows, translations


def receipt(alignment, decisions):
    return {"schemaVersion": "sermon-scripture-span-review-v1", "scriptureJsonSha256": l2_scripture.canonical_sha(alignment),
            "humanApproval": True, "reviewedBy": "reviewer", "reviewedAt": "2026-11-29T20:00:00+00:00",
            "spans": [{"spanId": span_id, "decision": decision} for span_id, decision in decisions.items()]}


def test_confirmed_whole_verses_become_cuv_text_one_verse_per_sentence():
    sentences = merged(READING, 3, 4)               # the reviewer re-cut 21:9 into one sentence
    alignment = l1_scripture.detect(manifest(sentences))
    reading = alignment["spans"][0]
    assert reading["decision"]["status"] == "proposed" and reading["sourceUnitIds"] == ["u0003", "u0004", "u0005"]
    review = receipt(alignment, {"s01": "confirmed", "s02": "confirmed"})
    jsonschema.validate(review, schema("sermon-scripture-span-review-v1"))
    rows, translations = run_files(sentences)
    result = l2_scripture.apply(alignment, locale="zh-Hans", sentences=rows, translations=translations, review=review)
    jsonschema.validate(result, schema("sermon-scripture-locale-application-v1"))
    assert result["status"] == "applied" and result["humanApproval"] is False
    library = cuv_scripture.CuvLibrary.from_path()
    units = result["spans"][0]["units"]
    assert [(u["sentenceId"], u["canonicalRef"]) for u in units] == [
        ("s0003", "REV 21:9"), ("s0004", "REV 21:10"), ("s0005", "REV 21:11")]
    for unit in units:
        assert unit["text"] == library.lookup(unit["canonicalRef"])["fullText"]
    assert "[" not in units[1]["spokenText"] and "[圣]" in units[1]["text"]
    # Confirmed, but a fragment: translated as spoken, and recorded as kept.
    assert result["spans"][1]["status"] == "skipped_partial" and result["spans"][1]["units"] == []
    assert result["spans"][1]["kept"], "a fragment sentence is recorded as kept as spoken"


def test_a_verse_read_only_in_part_replaces_its_whole_verse_sentences_and_keeps_the_fragment():
    """2026-11-30: a verse not read in full is not padded out. The sentences that hold whole
    verses are replaced; the sentence that holds only part of a verse stays as the speaker said."""
    sentences = merged(READING, 3, 4)               # 21:9 in one sentence, 21:10 in the next, 21:11 after it
    alignment = l1_scripture.detect(manifest(sentences))
    reading = alignment["spans"][0]
    half = next(verse for verse in reading["verses"] if verse["verse"] == 10)
    half["wholeVerse"] = False                              # the speaker stopped in the middle of verse 10
    reading["kind"] = "partial_quote"
    review = receipt(alignment, {"s01": "confirmed", "s02": "as_spoken"})
    rows, translations = run_files(sentences)
    result = l2_scripture.apply(alignment, locale="zh-Hans", sentences=rows, translations=translations, review=review)
    jsonschema.validate(result, schema("sermon-scripture-locale-application-v1"))
    span = result["spans"][0]
    assert span["status"] == "applied"
    assert [(unit["canonicalRef"], unit["sentenceId"]) for unit in span["units"]] == [
        ("REV 21:9", "s0003"), ("REV 21:11", "s0005")]
    assert span["kept"] == [{"sourceUnitId": "u0004", "reason": "skipped_partial"}]
    assert result["summary"]["sentencesReplaced"] == 2 and result["summary"]["sentencesKept"] == 1


def test_review_json_carries_the_verses_for_build_speech():
    sentences = merged(READING, 3, 4)
    alignment = l1_scripture.detect(manifest(sentences))
    rows, translations = run_files(sentences)
    result = l2_scripture.apply(alignment, locale="zh-Hans", sentences=rows, translations=translations,
                                review=receipt(alignment, {"s01": "confirmed"}))
    review = {"locale": "zh-Hans", "speaker": "x", "revisions": {"s0004": {"target": "旧", "note": "revised: tone"}}}
    updated = l2_scripture.review_with_verses(review, result)
    assert updated["revisions"]["s0004"]["target"].startswith("我被[圣]灵感动")
    assert updated["revisions"]["s0004"]["note"] == "scripture: cmn-cu89s REV 21:10; replaces: revised: tone"
    assert updated["spokenForms"] == {"[圣]": "圣"} and review["revisions"]["s0004"]["target"] == "旧"


KO_VERSES = {9: "절 아홉", 10: "절 열", 11: "절 열하나"}       # placeholder words, not scripture text


@pytest.mark.parametrize("locale,edition", [("ko", "NKRV-1998"), ("es", "RVR60-1960")])
def test_a_registered_edition_neither_verified_nor_authorized_is_never_used(locale, edition, tmp_path):
    sentences = merged(READING, 3, 4)
    alignment = l1_scripture.detect(manifest(sentences))
    rows, translations = run_files(sentences)
    result = l2_scripture.apply(alignment, locale=locale, sentences=rows, translations=translations,
                                review=receipt(alignment, {"s01": "confirmed"}), authorizations=tmp_path / "none.json")
    jsonschema.validate(result, schema("sermon-scripture-locale-application-v1"))
    assert result["status"] == "skipped_edition_not_verified" and result["edition"]["id"] == edition
    assert result["edition"]["verification"] == "third_party_claim_pending_publisher_comparison"
    assert {span["status"] for span in result["spans"]} == {"skipped_edition_not_verified"}
    assert all(span["units"] == [] for span in result["spans"])


def test_the_owner_authorization_enables_ko_and_es_without_relabelling_the_registry(tmp_path, monkeypatch):
    for locale, edition in (("ko", "NKRV-1998"), ("es", "RVR60-1960")):
        record = l2_scripture.edition_for(locale)
        assert record["id"] == edition and record["verification"] == "third_party_claim_pending_publisher_comparison"
        assert record["useAuthorization"]["authorizedAt"] == "2026-11-29" and record["useAuthorization"]["use"] == "whole_verse_replacement"
    assert l2_scripture.scripture_editions.EDITIONS["NKRV-1998"]["verification"] == l2_scripture.scripture_editions.PENDING
    # With the authorization, the stand-in file is read after its hash check and its verses are written.
    records = [{"book": "계", "chapter": 21, "verse": verse, "content": text} for verse, text in KO_VERSES.items()]
    (tmp_path / "NKRV-1998.json").write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
    spec = {**l2_scripture.scripture_editions.EDITIONS["NKRV-1998"],
            "sha256": l2_scripture.scripture_editions._sha256(tmp_path / "NKRV-1998.json")}
    monkeypatch.setitem(l2_scripture.scripture_editions.EDITIONS, "NKRV-1998", spec)
    sentences = merged(READING, 3, 4)
    alignment = l1_scripture.detect(manifest(sentences))
    rows, translations = run_files(sentences)
    result = l2_scripture.apply(alignment, locale="ko", sentences=rows, translations=translations,
                                review=receipt(alignment, {"s01": "confirmed"}), editions_directory=tmp_path)
    jsonschema.validate(result, schema("sermon-scripture-locale-application-v1"))
    assert result["status"] == "applied" and result["humanApproval"] is False
    assert result["edition"]["verification"] == "third_party_claim_pending_publisher_comparison"
    assert [unit["text"] for unit in result["spans"][0]["units"]] == [KO_VERSES[9], KO_VERSES[10], KO_VERSES[11]]
    # A wrong locale or a missing field authorizes nothing.
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"schemaVersion": "scripture-edition-use-v1", "editions": {"NKRV-1998": {"locale": "es", "use": "whole_verse_replacement",
                   "authorizedBy": "x", "authorizedAt": "2026-11-29", "basis": "x"}}}), encoding="utf-8")
    assert l2_scripture.use_authorization("NKRV-1998", "ko", bad) is None


def verified_ko(tmp_path, monkeypatch):
    """A stand-in NKRV file in the registry's flat format, registered as verified with its own hash."""
    records = [{"book": "계", "chapter": 21, "verse": verse, "content": text} for verse, text in KO_VERSES.items()]
    path = tmp_path / "NKRV-1998.json"
    path.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
    spec = {**l2_scripture.scripture_editions.EDITIONS["NKRV-1998"], "verification": l2_scripture.scripture_editions.VERIFIED,
            "sha256": l2_scripture.scripture_editions._sha256(path)}
    monkeypatch.setitem(l2_scripture.scripture_editions.EDITIONS, "NKRV-1998", spec)
    return tmp_path


def test_once_the_registry_says_verified_the_korean_verses_come_from_the_hash_checked_file(tmp_path, monkeypatch):
    directory = verified_ko(tmp_path, monkeypatch)
    sentences = merged(READING, 3, 4)
    alignment = l1_scripture.detect(manifest(sentences))
    rows, translations = run_files(sentences)
    for row in translations:
        row["locale"] = "ko"
    review = receipt(alignment, {"s01": "confirmed"})
    result = l2_scripture.apply(alignment, locale="ko", sentences=rows, translations=translations, review=review,
                                editions_directory=directory)
    jsonschema.validate(result, schema("sermon-scripture-locale-application-v1"))
    assert result["status"] == "applied" and result["edition"]["id"] == "NKRV-1998"
    assert [unit["text"] for unit in result["spans"][0]["units"]] == [KO_VERSES[9], KO_VERSES[10], KO_VERSES[11]]
    # The file changed after it was registered: nothing is replaced.
    (directory / "NKRV-1998.json").write_text("[]", encoding="utf-8")
    changed = l2_scripture.apply(alignment, locale="ko", sentences=rows, translations=translations, review=review,
                                 editions_directory=directory)
    assert changed["status"] == "skipped_edition_unavailable" and changed["summary"]["sentencesReplaced"] == 0


def test_a_locale_with_no_registered_edition_is_skipped():
    sentences = merged(READING, 3, 4)
    alignment = l1_scripture.detect(manifest(sentences))
    rows, translations = run_files(sentences)
    result = l2_scripture.apply(alignment, locale="fr", sentences=rows, translations=translations,
                                review=receipt(alignment, {"s01": "confirmed"}))
    assert result["status"] == "skipped_no_edition" and result["edition"] is None


def test_refusals_unconfirmed_split_verse_changed_range_and_stale_receipt():
    alignment = l1_scripture.detect(manifest())
    rows, translations = run_files(READING)
    unreviewed = l2_scripture.apply(alignment, locale="zh-Hans", sentences=rows, translations=translations, review=None)
    assert [s["status"] for s in unreviewed["spans"]] == ["skipped_unconfirmed", "skipped_unconfirmed"]
    split = l2_scripture.apply(alignment, locale="zh-Hans", sentences=rows, translations=translations,
                               review=receipt(alignment, {"s01": "confirmed"}))
    # The verse split by the transcription has no complete sentence, so it stays as spoken; the two
    # whole verses after it are still replaced (2026-11-30).
    assert split["spans"][0]["status"] == "applied" and split["status"] == "applied"
    assert [unit["canonicalRef"] for unit in split["spans"][0]["units"]] == ["REV 21:10", "REV 21:11"]
    assert [item["reason"] for item in split["spans"][0]["kept"]] == ["skipped_verse_across_units"] * 2
    moved = receipt(alignment, {"s01": "confirmed"})
    moved["spans"][0]["reference"] = {"book": "REV", "chapter": 21, "verseStart": 10, "verseEnd": 11}
    assert l2_scripture.apply(alignment, locale="zh-Hans", sentences=rows, translations=translations,
                              review=moved)["spans"][0]["status"] == "skipped_reference_changed"
    stale = receipt(alignment, {"s01": "confirmed"})
    stale["scriptureJsonSha256"] = "0" * 64
    with pytest.raises(l2_scripture.ApplicationError, match="review_binding_changed"):
        l2_scripture.apply(alignment, locale="zh-Hans", sentences=rows, translations=translations, review=stale)
    machine = receipt(alignment, {"s01": "confirmed"})
    machine["humanApproval"] = False
    with pytest.raises(l2_scripture.ApplicationError, match="review_not_human"):
        l2_scripture.apply(alignment, locale="zh-Hans", sentences=rows, translations=translations, review=machine)


def test_cli_writes_the_application_and_the_review(tmp_path):
    sentences = merged(READING, 3, 4)
    alignment = l1_scripture.detect(manifest(sentences))
    rows, translations = run_files(sentences)
    run = tmp_path / "run"
    run.mkdir()
    (run / "sentences.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    (run / "translations.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in translations), encoding="utf-8")
    (run / "review.json").write_text(json.dumps({"locale": "zh-Hans", "speaker": "x"}), encoding="utf-8")
    (tmp_path / "scripture.json").write_text(json.dumps(alignment), encoding="utf-8")
    (tmp_path / "review.json").write_text(json.dumps(receipt(alignment, {"s01": "confirmed"})), encoding="utf-8")
    code = l2_scripture.main(["--alignment", str(tmp_path / "scripture.json"), "--span-review", str(tmp_path / "review.json"),
                              "--run", str(run), "--locale", "zh-Hans", "--out", str(run / "scripture-zh-Hans.json"),
                              "--review", str(run / "review.json"), "--review-out", str(run / "review.json")])
    assert code == 0
    assert json.loads((run / "scripture-zh-Hans.json").read_text(encoding="utf-8"))["summary"]["sentencesReplaced"] == 3
    assert sorted(json.loads((run / "review.json").read_text(encoding="utf-8"))["revisions"]) == ["s0003", "s0004", "s0005"]
