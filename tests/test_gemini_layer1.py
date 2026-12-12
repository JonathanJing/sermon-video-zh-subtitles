"""Offline single-model Layer 1 contracts. No media, credentials or network required."""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
import wave

import pytest

from tongxing_production.source import gemini_layer1 as layer


def part(text, *tokens, start=0):
    return {"text": text, "audioTranscription": {"text": text, "words": [
        {"word": word, "startOffset": f"{(start+i)/5}s", "endOffset": f"{(start+i+1)/5}s"}
        for i, word in enumerate(tokens)]}}


def response(*parts):
    return {"modelVersion": layer.MODEL, "candidates": [{"finishReason": "STOP", "content": {"parts": list(parts)}}]}


def test_clause_boundaries_preserve_original_characters_and_ownership():
    payload = response(part('“Dr. A.A. Smith', '“Dr.', 'A.A.', 'Smith'),
                       part('read Rev. 3:16?” Yes!', 'read', 'Rev.', '3:', '16?”', 'Yes!', start=3))
    text, words = layer.parse_response(payload, 32000)
    rows = layer._units(words, [0.] * 200)
    assert [r["english"] for r in rows] == ['“Dr. A.A. Smith read Rev. 3:16?”', 'Yes!']
    assert text == ' '.join(r["english"] for r in rows)
    assert len({w["wordId"] for u in rows for w in u["words"]}) == len(words) == 8
    assert rows[0]["end"] == rows[1]["start"]
    assert words[3]["wordId"] == "p1-w0"


@pytest.mark.parametrize("bad", ["noOffset", "zero", "overlap", "missing", "extra", "empty", "truncated",
                                  "wrongModel", "conflict", "multiple", "outside", "submillisecond"])
def test_unusable_response_blocks_build(bad):
    a = part("Start now?", "Start", "now?")
    b = part("End.", "End.", start=2)
    data = response(a, b)
    word = a["audioTranscription"]["words"][0]
    if bad == "noOffset":
        del word["startOffset"]
    elif bad == "zero":
        word["endOffset"] = "0s"
    elif bad == "overlap":
        b["audioTranscription"]["words"][0]["startOffset"] = "0.399s"
    elif bad == "missing":
        word["word"] = "star"
    elif bad == "extra":
        a["audioTranscription"]["words"].pop()
    elif bad == "empty":
        data["candidates"][0]["content"]["parts"] = []
    elif bad == "truncated":
        data["candidates"][0]["finishReason"] = "MAX_TOKENS"
    elif bad == "wrongModel":
        data["modelVersion"] = "unknown"
    elif bad == "conflict":
        a["text"] = "Start now."
    elif bad == "multiple":
        data["candidates"] *= 2
    elif bad == "outside":
        b["audioTranscription"]["words"][0]["endOffset"] = "1.01s"
    elif bad == "submillisecond":
        word["endOffset"] = "0.0001s"
    with pytest.raises(ValueError):
        layer.parse_response(data, 16000)


def test_tail_requires_sustained_silence_and_keeps_raw():
    w = {"start": 0., "end": .8, "rawEnd": .8}
    assert layer._tail([600.] * 24 + [0.] * 56, w, 80.) == (.32, "gemini_large_trim")
    assert layer._tail([600.] * 66 + [0.] * 14, w, 80.)[0] == .8
    assert layer._tail([0.] * 80, w, 80.)[0] == .8
    assert w["rawEnd"] == .8


def test_neighbor_onset_does_not_override_a_final_isolated_sound():
    word = {"start": 0., "end": .8, "rawEnd": .8}
    levels = [500.] * 30 + [0.] * 46 + [300.] * 4
    assert layer._tail(levels + [0.] * 10, word, 60, at_boundary=True)[0] == .8
    assert layer._tail(levels + [300.] * 10, word, 60, at_boundary=True)[0] == .38


def test_continuous_tail_needs_both_sides_and_never_enters_next_word():
    word = {"end": .5, "rawEnd": .5}
    layer._continuous_tail(word, .7, [0.] * 50 + [100.] * 50, 60.)
    assert word["end"] == .5
    layer._continuous_tail(word, .7, [100.] * 100, 60.)
    assert word == {"end": .66, "rawEnd": .5, "extendedTail": True}
    word.update(end=.5)
    layer._continuous_tail(word, 1.5, [100.] * 150, 60.)
    assert word["end"] == .8


def test_long_split_needs_real_evidence():
    rows = [{"start": i, "end": i+1, "rawEnd": i+1, "before": " ", "text": "word"} for i in range(18)]
    assert layer._cuts(rows, [100.] * 1800, 30) == [(18, "end_of_audio")]
    rows[8]["text"] = "word,"
    assert layer._cuts(rows, [100.] * 1800, 30) == [(9, "clause_punctuation"), (18, "end_of_audio")]


@pytest.fixture
def inputs(tmp_path):
    wav = tmp_path / "source.wav"
    with wave.open(str(wav), "wb") as stream:
        stream.setparams((1, 2, 16000, 0, "NONE", ""))
        stream.writeframes(b"\0" * 32000)
    raw = tmp_path / "gemini.raw.json"
    layer.write_json(raw, response(part("No, not here. Next?", "No,", "not", "here.", "Next?")))
    source_url = "https://example.invalid/test"
    request = {"model": layer.MODEL, "temperature": 0, "audioTranscriptionConfig": {"wordTimestamp": True}}
    receipt = tmp_path / "gemini.replay.json"
    layer.write_json(receipt, {"schemaVersion": layer.REPLAY, "request": request, "model": layer.MODEL,
        "modelVersion": layer.MODEL, "requestSha256": layer.json_hash(request),
        "audioSha256": layer.file_hash(wav), "responseSha256": layer.file_hash(raw),
        "source": {"sourceId": "test", "date": "2026-11-08", "mediaSha256": "e" * 64,
                   "windowStart": 4., "windowEnd": 5., "mediaDurationSeconds": 12.,
                   "sourceUrlHash": sha256(source_url.encode()).hexdigest()}})
    return dict(wav=wav, receipt=receipt, source_url=source_url, raw=raw, out=tmp_path / "candidate")


def test_replay_is_window_relative_and_not_an_approval(inputs):
    summary = layer.build_candidate(**inputs)
    assert summary["replay"] and summary["units"] == 2
    m = json.loads((inputs["out"] / "anchor-manifest.json").read_bytes())
    assert m["input"]["gemini"]["windowStart"] == 4 and m["sourceUnits"][0]["start"] == 0
    assert m["humanReview"]["humanApproval"] is False and m["releaseEligible"] is False
    assert "gemini_negation" in layer.boundary_hints(m)["units"]["u0001"]
    assert layer.validate_response_binding(m, inputs["raw"]) == "No, not here. Next?"
    revised = deepcopy(m)
    unit = revised["sourceUnits"][0]
    layer.revise_words(unit, "No, not there!")
    layer.validate_response_binding(revised, inputs["raw"])
    assert unit["words"][-1]["originalText"] == "here."
    with pytest.raises(ValueError):
        layer.revise_words(unit, "No, there!")
    with pytest.raises(ValueError):
        layer.revise_words(unit, "not No there!")
    with pytest.raises(ValueError):
        unit["words"][-1]["originalText"] = "changed"
        layer.validate_response_binding(revised, inputs["raw"])


@pytest.mark.parametrize("field", ["audioSha256", "requestSha256", "responseSha256", "windowEnd", "sourceUrlHash"])
def test_replay_refuses_changed_inputs(inputs, field):
    value = json.loads(inputs["receipt"].read_bytes())
    if field in value:
        value[field] = "a" * 64
    else:
        value["source"][field] = 6 if field == "windowEnd" else "c" * 64
    layer.write_json(inputs["receipt"], value)
    with pytest.raises(ValueError):
        layer.build_candidate(**inputs)
    assert not inputs["out"].exists()


@pytest.mark.parametrize("change", ["duplicate", "earlyEnd", "pause", "lateWord", "dropped", "reordered"])
def test_unit_checks(inputs, change):
    layer.build_candidate(**inputs)
    m = json.loads((inputs["out"] / "anchor-manifest.json").read_bytes())
    u = m["sourceUnits"][0]
    if change == "duplicate":
        u["sourceWordIds"][0] = u["words"][0]["wordId"] = u["words"][1]["wordId"]
    elif change == "earlyEnd":
        u["end"] -= .2
    elif change == "pause":
        u["boundary"]["pauseAfterSeconds"] += .1
    elif change == "lateWord":
        u["words"][0]["end"] += .01
    elif change == "dropped":
        m["input"]["gemini"]["droppedWordIds"] = ["p0-w0"]
    else:
        m["sourceUnits"].reverse()
    with pytest.raises(ValueError):
        layer.validate_manifest(m)


def test_split_accounts_for_continuous_tail_without_changing_raw_words():
    words = [{"start": i, "end": i+1, "rawEnd": i+1, "before": " ", "text": "word"} for i in range(13)]
    words[5]["text"] = "word,"
    words[11].update(text="end.", end=11.90, rawEnd=11.90)
    words[12]["start"] = 12.3
    assert layer._cuts(words, [120.] * 1300, 20.) == [
        (6, "clause_punctuation"), (12, "punctuation"), (13, "end_of_audio")]
    assert words[11]["end"] == 11.9 and "extendedTail" not in words[11]
    assert layer._cuts(words, [0.] * 1300, 20.)[0] == (12, "punctuation")


def test_pause_before_sustained_onset_flagged_not_silently_trimmed():
    word = {"start": 0., "end": .8, "rawEnd": .8}
    levels = [500.] * 30 + [0.] * 34 + [300.] * 26
    assert layer._tail(levels, word, 60, at_boundary=True) == (.38, "gemini_large_trim")
    assert layer._tail(levels, word, 60)[0] == .8


def test_breath_detector_requires_distinct_unvoiced_noise_and_guards_sibilants():
    clip = [240.] * 25 + [5.] * 6 + [80.] * 20 + [0.] * 6
    low = [(v * .15)**2 for v in clip]
    power = [v**2 for v in clip]
    air = layer.edges._air_break
    assert 30 < air(clip, low, power, 30, 320, 70, len(clip)) < 41
    assert air(clip, power, power, 30, 320, 70, len(clip)) is None
    assert air(clip, low, [p * 2.6 for p in power], 30, 320, 70, len(clip)) is None
    assert air([80.]*57, low, power, 30, 320, 70, 57) is None


def test_weak_decay_keeps_an_isolated_final_burst(inputs):
    word = {"start": 0., "end": .8, "rawEnd": .8}
    with wave.open(str(inputs["wav"]), "rb") as audio:
        layer.edges.refine_end(word, [42.]*12 + [0.]*64 + [240.]*4 + [0.]*20, 200, 70, audio)
        assert word["end"] == .8
        layer.edges.refine_end(word, [42.]*12 + [0.]*88, 200, 70, audio)
    assert word["end"] == .20 and word["rawEnd"] == .8 and word["tailCorrection"] == "quiet_decay"


@pytest.mark.parametrize(("gap", "end"), [
    ([0.]*7 + [140.]*9 + [0.]*14, .4),
    ([0.]*12 + [140.]*9 + [0.]*14, .2),
    ([140.]*40 + [0.]*18, .64),
    ([140.]*40 + [0.]*8 + [140.]*12, .2),
    ([140.]*70, .2),
])
def test_short_release_needs_an_audible_return_then_quiet(gap, end):
    word = {"rawStart": 0., "start": 0., "end": .2, "rawEnd": .2}
    layer.edges.short_release(word, .2+len(gap)/100, [140.]*20 + gap, 40.)
    assert word["end"] == end and word["rawEnd"] == .2
    assert word["end"] <= .2+len(gap)/100-.04 + 1e-6


def test_adjacent_edges_need_sustained_silence_before_new_attack():
    w = dict(rawEnd=.4, end=.4)
    following = dict(rawStart=.4, start=.4, rawEnd=1.2)
    layer.edges.adjacent_onset(w, following, [200.]*60 + [0.]*10 + [200.]*50, 50)
    assert w["end"] == following["start"] == .4
    layer.edges.adjacent_onset(w, following, [200.]*60 + [0.]*40 + [200.]*20, 50)
    assert w["end"] == .64 and following["start"] == .96
    assert w["rawEnd"] == following["rawStart"] == .4
    assert w["tailCorrection"] == following["onsetCorrection"] == "shared_pause"


def test_new_onset_requires_a_quiet_lead_and_does_not_move_the_previous_word():
    w = dict(rawEnd=.4, end=.4)
    following = dict(rawStart=.4, start=.4, rawEnd=1.2)
    layer.edges.adjacent_onset(w, following, [200.]*40 + [0.]*30 + [200.]*50, 50)
    assert following["start"] == .66 and w["end"] == following["rawStart"] == .4
    assert following["onsetCorrection"] == "quiet_lead"


def test_short_coordinated_thought_is_preserved_but_long_restart_can_split():
    text = "We stayed here, and we waited together."
    _, words = layer.parse_response(response(part(text, *text.split())), 32000)
    for i,w in enumerate(words):
        w.update(start=i*.7, end=i*.7+.4, rawEnd=i*.7+.4)
    assert len(layer._cuts(words, [0.]*500, 60.)) == 1
    words[3]["text"] = "we"
    assert len(layer._cuts(words, [0.]*500, 60.)) == 1
    for word in words[3:]:
        for key in ("start", "end", "rawEnd"):
            word[key] += 1
    assert layer._cuts(words, [0.]*600, 60.)[0] == (3, "clause_restart")
    assert len(layer._cuts(words, [200.]*600, 60.)) == 1
    words[2]["text"] = "16,"
    assert len(layer._cuts(words, [0.]*600, 60.)) == 1


def test_near_limit_requires_clause_evidence_and_keeps_the_object():
    words = [dict(start=i, end=i+1, rawEnd=i+1, before=" ", text="word") for i in range(11)]
    words[6]["text"], words[7]["text"] = "finished,", "because"
    assert layer._cuts(words, [200.]*1200, 60.)[0] == (7, "clause_punctuation")
    words[6]["text"] = "from,"
    assert len(layer._cuts(words, [200.]*1200, 60.)) == 1
    words[6]["text"], words[7]["text"] = "finished,", "then"
    assert len(layer._cuts(words, [200.]*1200, 60.)) == 1
    words[6]["rawEnd"] = 6.6
    assert layer._cuts(words, [0.]*1200, 60.)[0] == (7, "clause_punctuation")
    words[6]["zeroDurationRepeat"] = True
    assert len(layer._cuts(words, [0.]*1200, 60.)) == 1


def test_shifted_start_cannot_bypass_response_binding(inputs):
    layer.build_candidate(**inputs)
    manifest = json.loads((inputs["out"] / "anchor-manifest.json").read_bytes())
    w = manifest["sourceUnits"][0]["words"][1]
    w["start"] += .01
    with pytest.raises(ValueError, match="onset"):
        layer.validate_manifest(manifest)
    w["onsetCorrection"] = "quiet_lead"
    with pytest.raises(ValueError, match="onset"):
        layer.validate_manifest(manifest)


def test_weak_tail_before_pickup_requires_a_quiet_floor_and_keeps_an_isolated_burst():
    decay = layer.edges._soft_decay
    assert decay([40.]*12 + [3.]*51 + [80.]*10, 200, [110.]*10) == 20
    assert decay([40.]*12 + [3.]*51 + [80.]*10, 200, [0.]*10) is None
    assert decay([3.]*80, 200, [110.]*10) is None
    late = [500.]*30 + [75.]*35 + [600.]*7 + [0.]*8
    assert decay(late, 500, [0.]*7 + [600.]*3) is None
    assert decay(late, 500, [600.]*10) is None
    assert decay([60.]*20 + [4.]*17 + [80.]*13, 200, [0.]*10) is None


def test_secondary_breath_check_rejects_vowels_and_late_sibilants():
    find = layer.edges._breath_after_voice
    clip = [450.]*20 + [15.]*4 + [150.]*25
    power = [v*v for v in clip]
    low = [p * (.7 if i < 20 else .09) for i, p in enumerate(power)]
    assert find(clip, low, power, 450, len(clip)) == 28
    assert find(clip, power, power, 450, len(clip)) is None
    diff = power.copy()
    diff[30:34] = [p * 2.5 for p in power[30:34]]
    assert find(clip, low, diff, 450, len(clip)) is None


def test_release_needs_both_spectrum_and_spelling_and_preserves_voiced_audio(monkeypatch):
    levels = [300.]*20 + [100.]*15 + [2.]*8
    word = dict(start=0., rawEnd=.8, end=.43, text="news.")
    refine = layer.edges.refine_release
    monkeypatch.setattr(layer.edges, "_bands", lambda *_: ([], [100.**2]*6))
    refine(word, levels, 300., None)
    assert word["end"] == .43
    monkeypatch.setattr(layer.edges, "_bands", lambda *_: ([], [170.**2]*6))
    vowel = dict(word, text="rescue.")
    refine(vowel, levels, 300., None)
    assert vowel["end"] == .43
    refine(word, levels, 300., None)
    assert word["end"] == .36 and word["rawEnd"] == .8 and word["releaseMarginMs"] == 10


def test_long_sentence_uses_masked_pause_only_if_no_regular_split():
    words = [{"start": i, "end": i+1, "rawEnd": i+1, "before": " ", "text": "word"} for i in range(14)]
    levels = [500.]*1400
    levels[630:695] = [0.]*65
    assert layer._cuts(words, levels, 60)[0] == (7, "audible_pause")
    words[7]["text"] = "word,"
    assert layer._cuts(words, levels, 60)[0] == (8, "clause_punctuation")


def test_missing_active_audio_flags_both_sentences_without_filling_gap():
    _, words = layer.parse_response(response(part("One.", "One."), part("Two.", "Two.", start=20)), 80000)
    rows = layer._units(words, [200.]*500)
    assert rows[0]["words"][-1]["gapHint"] and rows[1]["words"][0]["gapHint"]
    assert rows[0]["end"] <= .5 and rows[1]["start"] == 4.
    assert rows[0]["words"][-1]["rawEnd"] == .2


def test_long_word_release_requires_isolated_burst_and_bounded_extension():
    for extra, expected in [([0.]*35, .60), ([150.]*35, .4)]:
        w = dict(start=0., rawStart=0., rawEnd=.4, end=.4)
        levels = [160.]*35 + [0.]*5 + [160.]*16 + extra
        layer.edges.short_release(w, .91, levels, 40.)
        assert w["end"] == expected and w["rawEnd"] == .4


def test_isolated_end_needs_broadband_evidence_not_just_a_low_peak(monkeypatch):
    levels = [500.]*30 + [0.]*36 + [220.]*14
    pickup = layer.edges._pause_before_pickup
    for low, diff, expected in [(1., 1., None), (.1, 1.6, None), (.2, 1., 38)]:
        monkeypatch.setattr(layer.edges, "_bands", lambda *_: ([(220*low)**2]*14, [(220*diff)**2]*14))
        assert pickup(levels, [0.]*6, 30, 500, None, 0)[0] == expected


def test_stop_requires_new_onset_after_silence(monkeypatch):
    monkeypatch.setattr(layer.edges, "_bands", lambda *_: ([], [0.]*6))
    for following, end in [([0.]*6, .4), ([250.]*6, .34)]:
        word = dict(start=0., rawEnd=.4, end=.4, text="wait.")
        layer.edges.refine_release(word, [400.]*30 + [1.]*10 + following, 400., None)
        assert word["end"] == end


def test_v5_keeps_v4_margin_and_binds_new_flags_to_the_rules(inputs):
    layer.build_candidate(**inputs)
    m = json.loads((inputs["out"] / "anchor-manifest.json").read_bytes())
    unit = m["sourceUnits"][0]
    word = unit["words"][-1]
    unit["end"] = word["end"] = .55
    word.update(releaseMarginMs=40, tailCorrection="quiet_decay")
    unit["boundary"]["pauseAfterSeconds"] = .05
    m["policy"]["unitPolicy"] = "gemini-verbatim-clauses-v4"
    layer.validate_response_binding(m, inputs["raw"])
    word["driftHint"] = True
    with pytest.raises(ValueError, match="drift"):
        layer.validate_manifest(m)
    m["policy"]["unitPolicy"] = layer.POLICY
    layer.validate_manifest(m)
    assert "gemini_timing_drift" in layer.boundary_hints(m)["units"]["u0001"]
    word["tailCorrection"] = "background"
    with pytest.raises(ValueError, match="background"):
        layer.validate_manifest(m)


@pytest.mark.parametrize(("step", "gap", "active", "flag"), [
    (.113, 3., True, True), (.12, 3., True, False), (.213, 3., True, False),
    (.113, 1., True, False), (.113, 3., False, False),
])
def test_compressed_offsets_require_both_an_irregular_run_and_long_active_gap(step, gap, active, flag):
    tokens = "We saw it. There were many more to come. Now.".split()
    _, words = layer.parse_response(response(part(" ".join(tokens), *tokens)), 100000)
    for i, w in enumerate(words):
        offset = gap if i == len(words)-1 else 0
        t, end = round(i*step + offset, 3), round((i+1)*step + offset, 3)
        w.update(start=t, rawStart=t, end=end, rawEnd=end)
    original = [(w["rawStart"], w["rawEnd"]) for w in words]
    units = layer._units(words, [300. if active else 0.] * 600)
    assert len(units) == 3
    assert [w.get("driftHint", False) for w in words] == [flag]*9 + [False]
    assert original == [(w["rawStart"], w["rawEnd"]) for w in words]
    assert units[-2]["end"] <= original[-2][1]+.300001


@pytest.mark.parametrize(("text", "ratio", "quiet", "expected"), [
    ("this?", 1.7, 22, True), ("this?", 1., 22, False),
    ("we.", 1.7, 22, False), ("this?", 1.7, 12, False),
])
def test_consonant_bridge_requires_matching_spectrum_spelling_and_landing(monkeypatch, text, ratio, quiet, expected):
    levels = [250.]*10 + [1.]*5 + [120.]*36 + [1.]*quiet
    def bands(audio, start, end):
        return [0.]*(end-start), [(x*ratio)**2 for x in levels[start:end]]
    monkeypatch.setattr(layer.edges, "_bands", bands)
    w = dict(rawStart=0., rawEnd=.1, start=0., end=.1, text=text)
    layer.edges.recover_consonant(w, len(levels)/100, levels, 400., None)
    assert w["end"] == (.52 if expected else .1)
    assert w["rawEnd"] == .1
    assert w.get("extendedTail", False) is expected
    if expected:
        assert w["tailCorrection"] == "short_release" and w["tailHint"] == "gemini_consonant"


def test_detached_hiss_is_flagged_and_adjacent_word_is_untouched(monkeypatch):
    levels = [160.]*20 + [1.]*12 + [100.]*22 + [1.]*40
    monkeypatch.setattr(layer.edges, "_bands", lambda _, a, b: ([0.]*(b-a), [(x*1.7)**2 for x in levels[a:b]]))
    w = dict(rawStart=0., rawEnd=.34, start=0., end=.2, text="ends.")
    layer.edges.recover_consonant(w, .94, levels, 350., None)
    assert w["end"] == .2 and w["tailHint"] == "gemini_uncertain_release"
    w.update(end=.5, extendedTail=True, tailCorrection="shared_pause")
    layer.edges.recover_consonant(w, .94, levels, 350., None)
    assert w["end"] == .5 and w["tailCorrection"] == "shared_pause"


def test_background_needs_sustained_broadband_and_a_stop(monkeypatch):
    levels = [500.]*20 + [200.]*200
    low = [(x*.8 if i < 20 else x*.3)**2 for i, x in enumerate(levels)]
    diff = [x*x for x in levels]
    monkeypatch.setattr(layer.edges, "_bands", lambda _, a, b: (low[a:b], diff[a:b]))
    def check(text):
        word = dict(start=0., end=2.2, rawEnd=2.2, text=text)
        layer.edges.check_decay(word, levels, 400., None)
        return word
    assert check("stop.")["end"] == .28
    assert check("sing.")["end"] == 2.2
    assert check("sing.")["tailHint"] == "gemini_background"
    low[100:120] = [200.**2]*20
    assert check("stop.")["end"] == 2.2


def test_short_weak_breath_and_returning_vowel():
    levels = [220.]*18 + [10.]*6 + [75.]*28 + [2.]*10
    power = [x*x for x in levels]
    low = [p*(.7 if i < 18 else .05) for i, p in enumerate(power)]
    assert layer.edges._fading_voice(levels, low, power, 400., 52) == 26
    low[30:38] = power[30:38]
    assert layer.edges._fading_voice(levels, low, power, 400., 52) is None
    clip = [450.]*20 + [10.]*5 + [125.]*15 + [280.]*8 + [95.]*40
    low = [(x*(.8 if i < 20 else .5 if 40 <= i < 48 else .2))**2 for i, x in enumerate(clip)]
    cut = layer.edges._breath_after_voice(clip, low, [x*x for x in clip], 450., len(clip))
    assert cut is None or cut >= 48


def test_background_requires_v5_and_a_bound_multi_second_word(inputs):
    layer.build_candidate(**inputs)
    m = json.loads((inputs["out"] / "anchor-manifest.json").read_bytes())
    m["input"]["gemini"].update(audioSeconds=4., audioFrames=64000, windowEnd=8.)
    u = m["sourceUnits"][-1]
    w = u["words"][0]
    w.update(rawEnd=3., tailCorrection="background")
    u["end"] = w["end"] = .88
    layer.validate_manifest(m)
    assert {"gemini_background", "gemini_large_trim"} <= set(layer.boundary_hints(m)["units"]["u0002"])
    m["policy"]["unitPolicy"] = "gemini-verbatim-clauses-v4"
    with pytest.raises(ValueError, match="background"):
        layer.validate_manifest(m)


def test_v6_landing_ignores_a_click_but_preserves_returning_voice_and_hiss(monkeypatch):
    def check(again, hiss=False):
        levels = [400.]*22 + [2.]*200
        levels[165] = 58.
        levels[45:45+again] = [300.]*again
        low = [(.8*v)**2 for v in levels]
        diff = [v*v for v in levels]
        if hiss:
            levels[24:50] = [70.]*26
            diff[24:50] = [(70*1.75)**2]*26
        monkeypatch.setattr(layer.edges, "_bands", lambda _, a, b: (low[a:b], diff[a:b]))
        word = dict(start=0., rawStart=0., rawEnd=2.2, end=2.2, text="words." if hiss else "word.")
        layer.edges.settle_tail(word, 2.2, levels, 450., None)
        assert word["rawEnd"] == 2.2
        return word["end"]
    assert .22 <= check(0) <= .31
    assert check(20) >= .65
    assert check(0, True) >= .50


def test_room_transition_requires_a_voice_and_checks_the_entire_background():
    levels = [200.]*15 + [100.]*250
    low = [(.8*v if i < 15 else .25*v)**2 for i, v in enumerate(levels)]
    diff = [v*v for v in levels]
    assert layer.edges._room_transition(levels, low, diff) == 23
    assert layer.edges._room_transition(levels, [0.]*265, diff) is None
    low[180:200] = [90.**2]*20
    assert layer.edges._room_transition(levels, low, diff) is None


def test_weak_landing_preserves_a_fricative_and_a_new_vowel():
    rms = [100.]*20 + [12.]*60
    low = [80.**2]*20 + [3.**2]*60
    diff = [v*v for v in rms]
    fn = layer.edges._weak_word_pause
    assert fn(rms, low, diff, 200., 10) == 26
    diff[35:50] = [(12*1.6)**2]*15
    assert fn(rms, low, diff, 200., 10) is None
    low[30:50] = [10.**2]*20
    assert fn(rms, low, [v*v for v in rms], 200., 10) is None


def test_v6_recovery_needs_a_landing_before_the_next_word(monkeypatch):
    for landing in (False, True):
        levels = [220.]*50 + [0. if landing else 220.]*35
        low = [(.8*v)**2 for v in levels]
        monkeypatch.setattr(layer.edges, "_bands", lambda _, a, b: (low[a:b], [0.]*(b-a)))
        w = dict(start=0., rawStart=0., end=.30, rawEnd=.30, text="away.")
        layer.edges.settle_tail(w, .85, levels, 300., None)
        assert w["end"] == (.54 if landing else .30)
        assert w["rawEnd"] == .30


@pytest.mark.parametrize("quiet, expected", [(14, .10), (15, .54)])
def test_v6_long_extension_needs_full_quiet_landing(monkeypatch, quiet, expected):
    levels = [230.]*50 + [0.]*(4+quiet)
    low = [(.8*v)**2 for v in levels]
    monkeypatch.setattr(layer.edges, "_bands", lambda _, a, b: (low[a:b], [0.]*(b-a)))
    word = dict(start=0., rawStart=0., end=.10, rawEnd=.10, text="away.")
    layer.edges.settle_tail(word, len(levels)/100, levels, 300., None)
    assert word["end"] == expected
    if expected > .10:
        assert word["tailCorrection"] == "short_release"
        assert word["tailHint"] == "gemini_recovered_tail"
