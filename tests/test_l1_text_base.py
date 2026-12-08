"""Layer 1 text base, sentence cuts and re-alignment (DEV-L1-005/006/007).

gpt-transcribe text is the base, placed on the local recognizer's word times only to build the
alignment windows; the aligner is replaced by a fake that keeps or spreads those times, so these
tests cover what l1_anchor.py and l1_review_rows.py do with an aligner's answer, not the aligner.
"""
import json
from pathlib import Path
import sys
import wave

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments" / "sentence-first-agent"))
import l1_anchor  # noqa: E402
import l1_review_rows  # noqa: E402
from weekly_auto_helpers import HEARD_DIFFERENTLY, SENTENCES, fake_align, write_cohere, write_text_pass, write_wav  # noqa: E402

SHA = "cd" * 32


def timed(text: str, start: float = 0.0, step: float = 0.4, pause_before: dict | None = None) -> list[dict]:
    words, t = [], start
    for index, token in enumerate(text.split()):
        t += (pause_before or {}).get(index, 0.0)
        words.append({"text": token, "start": round(t, 3), "end": round(t + 0.3, 3)})
        t += step
    return words


def joined(groups):
    return [" ".join(w["text"] for w in group) for group in groups]


# ---- DEV-L1-006: where sentences close and where long ones are cut

def test_titles_initials_and_abbreviations_do_not_close_a_sentence():
    text = "Then Dr. Smith said the U.S. church is in Rev. 21 today. So am I. C. S. Lewis wrote it in A.D. 1952. Read Rom. 8 now."
    assert joined(l1_anchor.sentences(timed(text), 30.0)) == [
        "Then Dr. Smith said the U.S. church is in Rev. 21 today.", "So am I.", "C. S. Lewis wrote it in A.D. 1952.", "Read Rom. 8 now."]
    # a book abbreviation closes nothing only before a number
    assert joined(l1_anchor.sentences(timed("He read Rom. Then he left."), 30.0)) == ["He read Rom.", "Then he left."]


def test_a_long_sentence_without_a_pause_or_comma_is_not_cut_blindly_at_its_middle():
    words = timed(" ".join(f"w{i}" for i in range(39)) + " end.")
    groups = l1_anchor.sentences(words, 12.0)
    assert all(len(group) >= l1_anchor.MIN_CUT_WORDS for group in groups) and sum(map(len, groups)) == 40
    assert all(group[-1]["end"] - group[0]["start"] <= 12.0 for group in groups)


def test_a_long_sentence_prefers_a_comma_or_a_conjunction_and_never_leaves_one_word():
    text = ("w0 w1 w2 w3 w4 w5 w6 w7 w8 w9 w10 w11 w12, w13 w14 w15 w16 w17 w18 w19 w20 w21 w22 w23 w24 w25 w26 end.")
    assert [len(g) for g in l1_anchor.sentences(timed(text), 8.0)][0] == 13, "the cut follows the comma"
    # the biggest pause sits right after the first word: the cut keeps two words or more on each side
    edge = timed(" ".join(f"w{i}" for i in range(30)) + " end.", pause_before={1: 1.5})
    assert min(len(group) for group in l1_anchor.sentences(edge, 12.0)) >= 2
    # "Dr. | Smith" is never a cut, whatever the pause
    titled = timed("a b c d e f g h i j k l m n o Dr. Smith p q r s t u v w x y z end.", pause_before={16: 2.0})
    assert all(not group[-1]["text"] == "Dr." for group in l1_anchor.sentences(titled, 10.0))


def test_marks_without_letters_are_joined_to_a_word():
    assert l1_anchor.base_tokens('well — he said " yes " ( see ) “ no ” —') == ["well—", "he", "said", '"yes"', "(see)", "“no”—"]
    assert l1_anchor.tidy("He said , no more suffering .") == "He said, no more suffering."


# ---- DEV-L1-005: gpt-transcribe text as the base

def text_base_files(tmp_path, text=" ".join(SENTENCES)):
    layer1 = tmp_path / "layer1"
    reference = write_cohere(layer1 / "raw-cohere.json", layer1 / "words.json")
    write_text_pass(layer1, text, reference["duration"])
    l1_anchor.main(["base", "--reference", str(layer1 / "raw-cohere.json"), "--text-chunks", str(layer1 / "gpt-transcribe-chunks.json"),
                    "--duration", str(reference["duration"]), "--out", str(layer1 / "raw-text-base.json")])
    return layer1, reference


def build_from_base(tmp_path, *extra, aligned=True):
    layer1, reference = text_base_files(tmp_path)
    base = json.loads((layer1 / "raw-text-base.json").read_text())
    raw = layer1 / ("raw-aligned.json" if aligned else "raw-text-base.json")
    if aligned:
        raw.write_text(json.dumps(fake_align(base)))
    out = layer1 / "candidate"
    l1_anchor.main(["build", "--raw", str(raw), "--media-sha256", SHA, "--media-duration", str(reference["duration"]), "--out", str(out),
                    "--source-url", "https://example.invalid/folder", "--date", "2026-12-13", "--speaker-source", "single speaker; test",
                    "--timing-source", raw.name, "--timing-basis", "test aligner on the gpt-transcribe text",
                    "--crosscheck-raw", str(layer1 / "raw-cohere.json"), *extra])
    return layer1, out, json.loads((out / "anchor-manifest.json").read_text())


def test_the_base_places_the_text_on_the_reference_words_without_changing_it(tmp_path):
    layer1, reference = text_base_files(tmp_path)
    base = json.loads((layer1 / "raw-text-base.json").read_text())
    assert [w["word"] for w in base["words"]] == " ".join(SENTENCES).split(), "the text is the text pass, word for word"
    assert [s["text"] for s in base["segments"]] == SENTENCES
    mapping = base["textBase"]["mapping"]
    # "who is" against "who's" is a replaced pair; "of it all" was heard only by the reference
    assert (mapping["matched"], mapping["replaced"], mapping["inserted"], mapping["referenceOnly"]) == (45, 2, 0, 3)
    assert base["textBase"]["textModels"] == ["gpt-transcribe"] and base["textBase"]["reference"] == "raw-cohere.json"
    assert all(a["start"] <= b["start"] for a, b in zip(base["words"], base["words"][1:]))
    good = next(w for w in base["words"] if w["word"] == "Good")
    assert (good["start"], good["end"], good["timing"]) == (reference["words"][0]["start"], reference["words"][0]["end"], "matched")


def test_words_the_reference_did_not_hear_get_a_place_between_their_neighbours():
    reference = [{"text": t, "start": float(i), "end": i + 0.5} for i, t in enumerate("we are here".split())]
    placed, counts = l1_anchor.map_text("we are all here".split(), reference, 0.0, 3.0)
    assert counts == {"matched": 3, "replaced": 0, "inserted": 1, "unanchored": 0, "referenceOnly": 0}
    assert placed[2]["timing"] == "inserted" and 1.5 <= placed[2]["start"] < placed[2]["end"] <= 2.0
    alone, counts = l1_anchor.map_text("nobody heard this".split(), [], 4.0, 7.0)
    assert counts["unanchored"] == 3 and alone[0]["start"] == 4.0 and abs(alone[-1]["end"] - 7.0) < 1e-9


def test_the_table_is_cut_on_the_aligned_text_and_the_reference_reading_is_the_cross_check(tmp_path):
    layer1, out, manifest = build_from_base(tmp_path)
    assert [u["english"] for u in manifest["sourceUnits"]] == SENTENCES
    assert all(len(u["english"].split()) == len(u["words"]) for u in manifest["sourceUnits"]), "one timed word per written word"
    assert manifest["input"]["textBase"]["textModels"] == ["gpt-transcribe"] and "gpt-transcribe text as written" in manifest["policy"]["textSource"]
    check = json.loads((out / "english-crosscheck.json").read_text())
    assert check["source"] == "raw-cohere.json" and [u for u, row in check["units"].items() if not row["agrees"]] == ["u0004"]
    assert "who's at the center of it all" in check["units"]["u0004"]["secondPass"]
    hints = json.loads((out / "english-boundaries.json").read_text())
    assert hints["anchorManifestJsonSha256"] == l1_anchor.json_sha(manifest) and hints["units"] == {}


def test_a_text_base_that_was_not_aligned_is_refused(tmp_path):
    with pytest.raises(SystemExit, match="force-aligned"):
        build_from_base(tmp_path, aligned=False)


def test_boundary_hints_name_seams_low_scores_and_cuts_without_a_pause():
    units = [{"sourceUnitId": "u0001", "start": 0.0, "end": 1.0, "words": [{"text": "a", "start": 0.0, "end": 0.4}, {"text": "b.", "start": 0.5, "end": 1.0}]},
             {"sourceUnitId": "u0002", "start": 1.01, "end": 2.0, "words": [{"text": "c", "start": 1.01, "end": 1.5}, {"text": "d.", "start": 1.6, "end": 2.0}]},
             {"sourceUnitId": "u0003", "start": 3.0, "end": 4.0, "words": [{"text": "e", "start": 3.0, "end": 3.5}, {"text": "f.", "start": 3.6, "end": 4.0}]}]
    hints = l1_anchor.timing_hints([{"text": "f.", "start": 3.6, "end": 4.0, "score": 0.1}], [{"boundary": 3.3}])
    assert l1_anchor.boundary_report(units, hints) == {"u0001": ["no_pause"], "u0002": ["no_pause"], "u0003": ["seam", "low_edge_score"]}


# ---- DEV-L1-007: the edited text is aligned again; only moved edges come back

def realign(out: Path, manifest_path: Path, shift=None, threshold=0.3):
    l1_anchor.main(["realign-raw", "--manifest", str(manifest_path), "--out", str(out / "realign-raw.json")])
    raw = json.loads((out / "realign-raw.json").read_text())
    (out / "realign-aligned.json").write_text(json.dumps(fake_align(raw, shift)))
    l1_anchor.main(["realign-apply", "--manifest", str(manifest_path), "--aligned", str(out / "realign-aligned.json"),
                    "--threshold", str(threshold), "--out", str(out)])
    return json.loads((out / "anchor-manifest.json").read_text()), json.loads((out / "english-realign.json").read_text())


def test_an_edited_sentence_gets_words_for_its_new_text_and_can_be_split_afterwards(tmp_path):
    _, out, manifest = build_from_base(tmp_path)
    revised, _ = l1_anchor.revise_manifest(manifest, {"replace": {"u0005": "It is not the walls, no more suffering."}})
    assert [w["text"] for w in revised["sourceUnits"][4]["words"]] == ["It", "is", "not", "the", "walls."], "revise alone keeps the old words"
    revised_dir = tmp_path / "revised"
    l1_anchor.write_outputs(revised_dir, revised)
    after, report = realign(revised_dir, revised_dir / "anchor-manifest.json")
    unit = after["sourceUnits"][4]
    assert [w["text"] for w in unit["words"]] == "It is not the walls, no more suffering.".split()
    assert report["movedUnits"] == [] and report["beforeAnchorManifestJsonSha256"] == l1_anchor.json_sha(revised)
    assert report["anchorManifestJsonSha256"] == l1_anchor.json_sha(after)
    split, record = l1_anchor.revise_manifest(after, {"splitBefore": [{"sourceUnitId": "u0005", "word": 5}]})
    assert [u["english"] for u in split["sourceUnits"][4:6]] == ["It is not the walls,", "no more suffering."]
    assert record["splits"][0]["pieces"] == ["u0005", "u0005.2"]
    with pytest.raises(SystemExit, match="another sentence table"):
        l1_anchor.realign_apply(after, json.loads((revised_dir / "realign-aligned.json").read_text()), threshold=0.3)


def test_a_unit_whose_edge_moved_past_the_threshold_is_named(tmp_path):
    _, out, manifest = build_from_base(tmp_path)
    revised, _ = l1_anchor.revise_manifest(manifest, {"replace": {"u0003": "The writer says the city had twelve gates."}})
    revised_dir = tmp_path / "revised"
    l1_anchor.write_outputs(revised_dir, revised)
    after, report = realign(revised_dir, revised_dir / "anchor-manifest.json", shift={"twelve": 0.5})
    assert [row["sourceUnitId"] for row in report["movedUnits"]] == ["u0003"] and report["movedUnits"][0]["startShiftSeconds"] == 0.5
    assert after["sourceUnits"][2]["start"] == revised["sourceUnits"][2]["start"] + 0.5
    small, report = realign(tmp_path / "small", _write(tmp_path / "small", revised), shift={"twelve": 0.2})
    assert report["movedUnits"] == []


def _write(folder: Path, manifest: dict) -> Path:
    l1_anchor.write_outputs(folder, manifest)
    return folder / "anchor-manifest.json"


def test_review_rows_flag_boundary_hints_and_moved_units_and_ignore_hints_for_another_table(tmp_path):
    _, out, manifest = build_from_base(tmp_path)
    revised, _ = l1_anchor.revise_manifest(manifest, {"replace": {"u0003": "The writer says the city had twelve gates."}})
    folder = tmp_path / "revised"
    after, _ = realign(folder, _write(folder, revised), shift={"twelve": 0.5})
    hints = json.loads((folder / "english-boundaries.json").read_text())
    hints["units"] = {"u0006": ["seam", "no_pause"]}
    (folder / "english-boundaries.json").write_text(json.dumps(hints))
    write_wav(tmp_path / "source.wav", after["input"]["mediaDurationSeconds"])
    review = tmp_path / "review"
    args = ["--manifest", str(folder / "anchor-manifest.json"), "--audio", str(tmp_path / "source.wav"), "--out", str(review),
            "--boundaries", str(folder / "english-boundaries.json"), "--realign", str(folder / "english-realign.json")]
    l1_review_rows.main(args)
    rows = {row["id"]: row for row in json.loads((review / "rows.json").read_text())["rows"]}
    assert "moved" in rows["u0003"]["flags"] and rows["u0003"]["moved"]["startShiftSeconds"] == 0.5
    assert abs(rows["u0003"]["moved"]["endShiftSeconds"]) < 0.05
    assert "boundary" in rows["u0006"]["flags"] and rows["u0006"]["boundary"] == ["两段对齐的交界", "边界处没有停顿"]
    assert rows["u0006"]["boundaryEn"] == ["where two alignment passes meet", "no pause at the boundary"]
    data = json.loads((review / "rows.json").read_text())
    assert data["summary"]["transcriptionEn"].startswith("gpt-transcribe gives the text")
    # a hint file of another table is left out, not trusted
    stale = tmp_path / "stale.json"
    stale.write_text(json.dumps({**hints, "anchorManifestJsonSha256": "0" * 64}))
    l1_review_rows.main([*args[:6], "--boundaries", str(stale)])
    assert all("boundary" not in row["flags"] and "moved" not in row["flags"]
               for row in json.loads((review / "rows.json").read_text())["rows"])
    with wave.open(str(review / "slices" / "u0003.wav")) as clip:
        assert abs(clip.getnframes() / 16000 - (after["sourceUnits"][2]["end"] - after["sourceUnits"][2]["start"])) < 0.001


def test_revise_carries_the_time_based_hints_into_the_new_units(tmp_path):
    _, out, manifest = build_from_base(tmp_path)
    hints = json.loads((out / "english-boundaries.json").read_text())
    hints["seams"] = [manifest["sourceUnits"][5]["words"][1]["start"]]
    (out / "english-boundaries.json").write_text(json.dumps(hints))
    edits = tmp_path / "edits.json"
    edits.write_text(json.dumps({"mergeWithPrevious": ["u0006"]}))
    l1_anchor.main(["revise", "--candidate", str(out / "anchor-manifest.json"), "--edits", str(edits), "--out", str(tmp_path / "next"),
                    "--boundaries", str(out / "english-boundaries.json")])
    carried = json.loads((tmp_path / "next" / "english-boundaries.json").read_text())
    revised = json.loads((tmp_path / "next" / "anchor-manifest.json").read_text())
    assert carried["anchorManifestJsonSha256"] == l1_anchor.json_sha(revised) and carried["units"] == {"u0005": ["seam"]}
