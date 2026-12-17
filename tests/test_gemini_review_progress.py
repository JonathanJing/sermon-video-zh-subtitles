"""The review index follows the weekly production's frozen Layer 1 route."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "ops"))
import review_gates  # noqa: E402
import weekly_auto  # noqa: E402


@pytest.fixture
def weekly(tmp_path):
    driver = weekly_auto.Driver(tmp_path, local={}, push=False)
    record = {"production": "test-sermon", "state": "running", "through": "layer1",
              "transcriptionRoute": weekly_auto.GEMINI_ROUTE, "geminiSettingsSha256": "ab" * 32}
    stages = driver.stage_list(record)
    record["stages"] = {name: {"state": "done"} for name in stages if name != "handoff"}
    return driver.store, record


def progress(store, record):
    store.write_production(record)
    index = store.index(record["production"])
    return index, {row["id"]: row["state"] for row in index["progress"]["layers"]}


def test_gemini_index_waits_for_review_and_finishes_without_a_second_pass(weekly):
    store, record = weekly
    stages = record["stages"]
    assert tuple(name for name in stages if review_gates.layer_of(name) == "l1") == review_gates.GEMINI_L1_STAGES
    assert "l1.prompt" not in stages and "l1.whisperx" not in stages
    stages["wait.review"]["state"] = "waiting"
    index, layers = progress(store, record)
    assert index["progress"]["current"]["stage"] == "wait.review"
    assert index["stages"]["wait.review"]["state"] == "waiting"
    assert layers["l1"] == "running" and layers["l2"] == "pending"

    stages["wait.review"]["state"] = "done"
    record["state"] = "layer1_ready"
    assert progress(store, record)[1] == {"l0": "done", "l1": "done", "l2": "pending", "l3": "pending", "l4": "pending"}
    record["state"] = "running"
    stages["l2.start"] = {"state": "running"}
    _, layers = progress(store, record)
    assert layers["l1"] == "done" and layers["l2"] == "running"


@pytest.mark.parametrize("missing", review_gates.GEMINI_L1_STAGES)
def test_gemini_index_requires_every_native_stage(weekly, missing):
    store, record = weekly
    del record["stages"][missing]
    assert progress(store, record)[1]["l1"] != "done"


def test_legacy_and_incomplete_records_cannot_infer_gemini_from_absent_stages(weekly):
    store, record = weekly
    del record["geminiSettingsSha256"]
    assert progress(store, record)[1]["l1"] != "done"
    del record["transcriptionRoute"]
    assert progress(store, record)[1]["l1"] != "done"
    record["stages"].update({"l1.prompt": {"state": "done"}, "l1.whisperx": {"state": "done"}})
    del record["stages"]["l1.scripture"]  # Historical runs may predate scripture marking.
    assert progress(store, record)[1]["l1"] == "done"


def test_podcast_index_keeps_its_own_stages(tmp_path):
    store = review_gates.Store(tmp_path)
    record = {"production": "test-podcast", "kind": "podcast", "state": "running",
              "stages": {"l1.speakers": {"state": "waiting"}, "gate.english": {"state": "done"}}}
    assert progress(store, record)[1]["l1"] == "running"
    record["stages"]["l1.speakers"]["state"] = "skipped"
    assert progress(store, record)[1]["l1"] == "done"
