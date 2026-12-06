"""The cloud review contracts: three schemas and the rules that guard the write paths.

Design stage: nothing here is deployed. These checks only keep the example payloads and the two
rules files from drifting before the first deploy; the Firestore rules still need the emulator run
listed in docs/design/review-hub-cloud-view-and-intents.zh.md.
"""
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HUB = ROOT / "services" / "review-hub"
EXAMPLES = HUB / "examples"

CONTRACTS = {"review-hub-view-v1": "hub-view",
             "review-decision-intent-v1": "decision-intent",
             "review-decision-receipt-v1": "decision-receipt"}


def schema(name):
    return json.loads((ROOT / "schemas" / f"{name}.schema.json").read_text(encoding="utf-8"))


def example(name):
    return json.loads((EXAMPLES / f"{CONTRACTS[name]}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", sorted(CONTRACTS))
def test_the_examples_match_the_contracts(name):
    jsonschema = pytest.importorskip("jsonschema")
    jsonschema.validate(example(name), schema(name))


def test_an_unknown_field_is_refused():
    jsonschema = pytest.importorskip("jsonschema")
    payload = example("review-decision-intent-v1")
    payload["approvedByCloud"] = True                      # the cloud must never carry an approval of its own
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(payload, schema("review-decision-intent-v1"))


def test_the_realtime_database_rules_only_let_the_publisher_write_the_view():
    rules = json.loads((HUB / "database.rules.json").read_text(encoding="utf-8"))["rules"]
    assert rules[".read"] is False and rules[".write"] is False, "default deny"
    view = rules["view"]["$production"]
    assert "reviewPublisher == true" in view[".write"] and "reviewPublisher" not in view[".read"]
    assert "reviewer == true" in view[".read"]
    assert "newData.val() >= data.val()" in view["sequence"][".validate"], "a snapshot never goes backwards"


def test_the_firestore_rules_keep_intents_append_only_and_receipts_server_only():
    text = (HUB / "firestore.rules").read_text(encoding="utf-8")
    assert "match /{document=**} { allow read, write: if false; }" in text, "default deny"
    assert "allow update, delete: if false;" in text, "an intent is never rewritten"
    receipts = text.split("match /productions/{production}/receipts/{intentId}", 1)[1].split("match", 1)[0]
    assert "allow write: if false" in receipts, "a receipt mirror is written by the Mac, not by a browser"
    assert "request.auth.token.reviewer == true" in text
    assert "get(/databases/$(database)/documents/productions/$(production)/gates/$(request.resource.data.gateId))" in text
