"""Offline checks for the paired context experiment. No CLI calls."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments/layer2-translation-ab"))
import context_dedup as ab  # noqa: E402
import context_review as review  # noqa: E402


@pytest.mark.parametrize("size", [1, 2, 7, 12, 17, 460])
def test_round_trip_windows_with_real_split(tmp_path, size):
    rows = [{"id": str(i), "english": f"text {i}", "speakerId": str(i % 2)} for i in range(size)]
    ab.parts.write_rows(tmp_path / "sentences.jsonl", rows)
    ab.parts.split(tmp_path, 4, None, {})
    joined = []
    for path in sorted((tmp_path / "translate").glob("input-*.jsonl")):
        group = ab.parts.rows(path)
        first, *core, last = ab.compact(group)
        joined.extend(r["id"] for r in core)
        assert [r["speaker"] for r in core] == [r["speaker"] for r in group]
        assert first == {"before": group[0]["before"]}
        assert last == {"after": group[-1]["after"]}
        assert all("before" not in r and "after" not in r for r in core)
    assert joined == [r["id"] for r in rows]


def test_context_drift_and_coverage_are_fatal():
    rows = [{"id": "a", "before": [], "english": "a", "after": ["other"]},
            {"id": "b", "before": ["a"], "english": "b", "after": []}]
    with pytest.raises(ValueError, match="reconstruct"):
        ab.compact(rows)
    with pytest.raises(ValueError, match="ID"):
        ab.validate(rows, '{"id":"a"}')
    with pytest.raises(ValueError, match="translation"):
        ab.validate(rows[:1], json.dumps(dict(id="a", target=" ", locale="zh-Hans", reviewNote="pass")))


def test_unknown_dispatch_never_retried(tmp_path):
    (tmp_path / "1A.intent").touch()
    transport = SimpleNamespace(cli_path="must-not-execute", model="opus", effort="high", execution_identity={})
    with pytest.raises(FileExistsError):
        ab.invoke(tmp_path, "1A", "x", transport)


def test_blind_decode_and_ties():
    a = [dict(id=str(i), target="a") for i in range(4)]
    b = [dict(id=str(i), target="b" if i < 3 else "a") for i in range(4)]
    arms = {"A": a, "B": b}
    votes = [("0", "L", "meaning"), ("1", "R", "number")]
    left = {"0": "B", "1": "A"}
    assert review.decode(arms, left, votes) == {"0": "B", "1": "B"}
    assert review.compare(a, arms, left, [votes, votes[:1]]) == {
        "A": 0, "B": 1, "tie": 2, "identical": 1, "oneOnly": 1, "split": 0}
    ratings = [("0", "L", "【保真】meaning"), ("1", "R", "【术语】term")]
    other = [ratings[0], ("1", "R", "【口播】speech")]
    assert review.consensus_reasons(arms, left, [ratings, other])["B"] == {"fidelity": 1, "mixed": 1}
    for bad in (votes * 2, [("3", "L", "identical")], [("1", "A", "unblinded")]):
        with pytest.raises(ValueError):
            review.decode(arms, left, bad)


def test_report_verifies_model_and_includes_cached_tokens(tmp_path):
    path = tmp_path / "1A.response"
    response = dict(num_turns=1, modelUsage={"m": {}}, result="ok", duration_api_ms=25,
                    usage=dict(input_tokens=7, cache_read_input_tokens=11,
                               cache_creation_input_tokens=12, output_tokens=20))
    path.write_bytes(ab.encode(dict(exit=0, seconds=1.25, stdout=json.dumps(response))))
    result, stats = ab.parse_response(path, "1A", "hello", "m")
    assert result == "ok"
    assert stats["inputTokens"] == 30 and stats["totalTokens"] == 50
    with pytest.raises(ValueError, match="model"):
        ab.parse_response(path, "1A", "hello", "other")


def test_blind_artifacts_replay_and_reject_tampering(tmp_path):
    jobs = {}
    for arm in "AB":
        key = "1" + arm
        jobs[key] = ([dict(id="s1", english="test")], arm)
        result = json.dumps(dict(id="s1", locale="zh-Hans", target=arm, reviewNote="pass"))
        path = tmp_path / f"{key}.response"
        response = dict(num_turns=1, modelUsage={"m": {}}, result=result, duration_api_ms=25,
                        usage=dict(input_tokens=5, cache_read_input_tokens=0,
                                   cache_creation_input_tokens=0, output_tokens=20))
        path.write_bytes(ab.encode(dict(exit=0, seconds=1, stdout=json.dumps(response))))
        (_, stats) = ab.parse_response(path, key, arm, "m")
        (tmp_path / f"{key}.metrics").write_bytes(ab.encode(stats))
        intent = dict(prompt=ab.sha(arm.encode()), runtime={"model": "m"})
        (tmp_path / f"{key}.intent").write_bytes(ab.encode(intent))
    assert review.blind(tmp_path, 1, jobs) == review.blind(tmp_path, 1, jobs)
    (tmp_path / "1B.metrics").write_text("{}")
    with pytest.raises(ValueError, match="metrics"):
        review.blind(tmp_path, 1, jobs)
