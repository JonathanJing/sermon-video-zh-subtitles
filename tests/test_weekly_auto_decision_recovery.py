"""Run the weekly driver through a transient failure applying a stored English review."""

import datetime as dt
import json

import pytest

from test_weekly_auto import driver, kickoff_payload, start, submit, weekly_auto  # noqa: F401


@pytest.mark.parametrize("verdict", ["approved", "changes_requested"])
def test_explicit_retry_recovers_the_original_decision_without_resubmission(driver, monkeypatch, verdict):
    production = start(driver)["production"]
    gate_id = "l1.english-review"
    submit(driver, production, "l0.decisions", kickoff_payload(driver, production), key="a" * 20)
    driver.advance(production)
    gate_before = driver.store.gate(production, gate_id)
    candidate = driver.source_run(driver.store.production(production)) / "layer1" / "candidate" / "anchor-manifest.json"
    original_table = candidate.read_bytes()
    real_revise = driver.revise_english
    attempts = []

    def transient(record, source, edits, output):
        attempts.append(output)
        if len(attempts) == 1:
            (output / candidate.name).write_text("partial output for the replacement", encoding="utf-8")
            raise weekly_auto.StageError("process", "synthetic temporary alignment failure")
        return real_revise(record, source, edits, output)

    monkeypatch.setattr(driver, "revise_english", transient)
    item = submit(driver, production, gate_id, {"edits": {"replace": {"u0003": "This is the revised sentence."}}},
                  verdict=verdict, key="e" * 20)
    driver.advance(production)
    failed = driver.store.outcome(production, gate_id, item["decisionId"])
    assert failed["outcome"] == "failed" and failed["retryable"] is True
    assert driver.store.gate(production, gate_id)["state"] == "submitted"
    assert candidate.read_bytes() == original_table
    driver.advance(production)
    assert len(attempts) == 1, "the scheduled driver does not repeat a reported failure"

    record = driver.advance(production, retry=True)
    new_gate = driver.store.gate(production, gate_id)
    assert len(attempts) >= 2
    assert driver.store.outcome(production, gate_id, item["decisionId"])["outcome"] == "applied"
    if verdict == "approved":
        assert record["state"] == "layer1_ready" and new_gate["state"] == "applied"
        assert new_gate["revision"] == gate_before["revision"]
    else:
        assert new_gate["revision"] == gate_before["revision"] + 1 and new_gate["state"] == "open"


def test_archived_production_can_settle_one_of_two_legacy_reservations(driver, tmp_path, monkeypatch):
    name = "20261121-sermon"
    archive = driver.store.root / "archive" / name
    weekly_auto.review_gates.write_json(archive / "production.json", {"production": name, "state": "failed", "stages": {}})
    entry = {"id": f"{name}:l1.transcribe:1", "production": name, "stage": "l1.transcribe",
             "state": "unknown", "reservedUsd": 2, "actualUsd": None}
    ledgers = [weekly_auto.Budget(tmp_path, 50, dt.date(2026, 11, day)).path for day in (22, 23)]
    for path in ledgers:
        weekly_auto.review_gates.write_json(path, {"schemaVersion": "weekly-auto-budget-v1", "entries": [entry]})
    monkeypatch.setattr(weekly_auto, "SUPPORT", tmp_path / "support")
    monkeypatch.setattr(weekly_auto, "Driver", lambda *args, **kwargs: driver)
    args = ["--work-root", str(tmp_path), "reconcile", "--production", name, "--outcome", "not_charged"]

    with pytest.raises(SystemExit, match="--entry-id"):
        weekly_auto.main(args)
    assert [weekly_auto.read_json(path)["entries"][0]["state"] for path in ledgers] == ["unknown", "unknown"]
    assert weekly_auto.main([*args, "--entry-id", f"{ledgers[0].stem}:{entry['id']}"]) == 0
    assert [weekly_auto.read_json(path)["entries"][0]["state"] for path in ledgers] == ["released", "unknown"]
    assert json.loads((archive / "events.ndjson").read_text())["event"] == "budget.reconciled"
    assert not driver.store.production_dir(name).exists()
