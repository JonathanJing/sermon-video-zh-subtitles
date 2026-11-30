"""apps/review-web: the human review pages (static checks, no browser)."""
import json
from pathlib import Path
import re
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "apps" / "review-web"
sys.path.insert(0, str(ROOT / "tools" / "ops"))
import production_notices as notices  # noqa: E402

GATE_KINDS = ["decisions", "english", "speakers", "track", "publish", "confirm", "poster"]
PAGES = ["index", *GATE_KINDS]


def schema(name):
    return json.loads((ROOT / "schemas" / f"sermon-review-{name}-v1.schema.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("page", PAGES)
def test_page_obeys_the_strict_csp(page):
    html = (WEB / f"{page}.html").read_text(encoding="utf-8")
    assert not re.search(r"<style\b", html) and not re.search(r"\sstyle\s*=", html), "no inline styles"
    assert not re.search(r"\son[a-z]+\s*=", html), "no inline event handlers"
    assert "javascript:" not in html
    sources = re.findall(r"<script[^>]*\bsrc=\"([^\"]+)\"", html)
    assert sources == ["theme.js", f"{page}.mjs"], "only the blocking theme script and the page module"
    assert len(re.findall(r"<script\b", html)) == 2, "no inline script"
    assert re.findall(r"<link[^>]*href=\"([^\"]+)\"", html) == ["review.css"]
    assert not re.search(r"(?:src|href)=\"(?:https?:)?//", html), "everything is self-hosted"
    assert '<html lang="zh-Hans" data-theme="dark">' in html and 'name="robots" content="noindex"' in html


def test_a_waiting_step_shows_a_review_reminder_at_the_top():
    gate = (WEB / "gate.mjs").read_text(encoding="utf-8")
    assert "需要你审核" in gate and "这一步在等你下结论" in gate
    assert 'h("a", { class: "strip-go", href: "#actions", text: "去下结论 ›" })' in gate
    index = (WEB / "index.mjs").read_text(encoding="utf-8")
    assert "需要你审核 · ${open.length} 步" in index and 'text: "去审核 ›"' in index
    css = (WEB / "review.css").read_text(encoding="utf-8")
    assert ".label-strip.needs-review" in css and ".label-strip .strip-go" in css


@pytest.mark.parametrize("kind", GATE_KINDS)
def test_gate_page_has_the_decision_bar_and_its_checks(kind):
    html = (WEB / f"{kind}.html").read_text(encoding="utf-8")
    assert f'<body data-kind="{kind}">' in html
    for element in ("label-strip", "bindings", "note", "result", "actions", "hint", "approve",
                    "request-changes", "confirm-dialog", "confirm-summary", "confirm-send", "confirm-cancel", "submit-error"):
        assert f'id="{element}"' in html, element
    names = re.findall(r'data-(?:check|affirm)="([A-Za-z]+)"', html)
    assert names and len(names) == len(set(names))
    # Approving is one action on every page: what it confirms is listed, nothing has to be ticked first,
    # and items the reviewer did not mark pass by default (user decision 2026-11-29).
    assert 'data-check="' not in html and 'id="checks"' not in html and re.findall(r'data-affirm="', html)
    if kind == "english":
        assert 'type="checkbox"' not in html and len(re.findall(r'data-affirm="', html)) == 5
        assert "按默认通过" in html
    module = (WEB / f"{kind}.mjs").read_text(encoding="utf-8")
    assert f'loadGate("{kind}")' in module and "setupDecision(gate" in module
    assert "gate.labels.rehearsal" in (WEB / "gate.mjs").read_text(encoding="utf-8"), "a rehearsal is labelled on every page"


def test_modules_never_build_html_from_strings():
    for module in WEB.glob("*.mjs"):
        text = module.read_text(encoding="utf-8")
        for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
            assert banned not in text, f"{module.name}: {banned}"
    assert 'setAttribute("style"' not in (WEB / "gate.mjs").read_text(encoding="utf-8")


@pytest.mark.parametrize("kind", GATE_KINDS)
def test_demo_gate_matches_the_schema(kind):
    jsonschema = pytest.importorskip("jsonschema")
    gate = json.loads((WEB / "demo" / f"{kind}.json").read_text(encoding="utf-8"))
    jsonschema.validate(gate, schema("gate"))
    assert gate["kind"] == kind and gate["state"] == "open"
    assert gate["labels"] == {"machineGenerated": True, "humanApproval": False}, "a page shows machine output until a receipt exists"
    assert gate["viewer"]["source"] == "demo"


def test_demo_index_matches_the_schema_and_links_every_kind():
    jsonschema = pytest.importorskip("jsonschema")
    index = json.loads((WEB / "demo" / "index.json").read_text(encoding="utf-8"))
    jsonschema.validate(index, schema("index"))
    assert {gate["kind"] for gate in index["gates"]} == set(GATE_KINDS)
    pages = dict(re.findall(r"(\w+): \"(\w+\.html)\"", (WEB / "index.mjs").read_text(encoding="utf-8")))
    assert pages == {kind: f"{kind}.html" for kind in GATE_KINDS}


def test_decision_schema_binds_revision_and_hashes_and_wants_every_check_for_an_approval():
    jsonschema = pytest.importorskip("jsonschema")
    decision = {"schemaVersion": "sermon-review-decision-v1", "gateId": "l1.english-review", "kind": "english",
                "production": "demo-20261129-sample", "locale": None, "revision": 1, "bindings": {"anchorManifestJsonSha256": "ab" * 32},
                "verdict": "approved", "checks": {"sourceIdentity": True, "window": True}, "payload": {}, "note": "",
                "idempotencyKey": "0123456789abcdef0123", "client": {"submittedAt": "2026-11-29T04:00:00Z", "userAgent": "test"}}
    jsonschema.validate(decision, schema("decision"))
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**decision, "checks": {"sourceIdentity": True, "window": False}}, schema("decision"))
    jsonschema.validate({**decision, "verdict": "changes_requested", "checks": {"window": False}}, schema("decision"))
    for missing in ("revision", "bindings", "idempotencyKey"):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate({k: v for k, v in decision.items() if k != missing}, schema("decision"))
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**decision, "bindings": {}}, schema("decision"))


def test_every_gate_kind_has_a_page_a_notice_and_a_schema_entry():
    assert sorted(notices.GATES) == sorted(GATE_KINDS) == sorted(schema("gate")["properties"]["kind"]["enum"])
    for kind, gate in notices.GATES.items():
        assert (WEB / gate["page"]).is_file() and gate["page"] == f"{kind}.html"


def test_the_kickoff_page_reads_a_declared_passage_with_the_drivers_book_table():
    """The page checks a typed passage before it is sent; the table it checks with is the one the Mac reads with."""
    sys.path.insert(0, str(ROOT / "experiments" / "sentence-first-agent"))
    import l1_scripture

    passages = json.loads((WEB / "demo" / "decisions.json").read_text(encoding="utf-8"))["data"]["passages"]
    assert passages["books"] == l1_scripture.book_table()
    offered = l1_scripture.read_passages(passages["unparsed"] + passages["value"])
    assert (passages["value"], passages["unparsed"], passages["chapters"]) == (offered["understood"], offered["unparsed"], offered["chapters"])
    page, html = (WEB / "decisions.mjs").read_text(encoding="utf-8"), (WEB / "decisions.html").read_text(encoding="utf-8")
    assert 'id="passages-card"' in html and 'id="passages"' in html and 'from "./passages.mjs"' in page
    assert "passages: read.understood" in page and "read.unparsed.length" in page, "a passage the page cannot read blocks the kickoff"
    driver = (ROOT / "tools" / "ops" / "weekly_auto.py").read_text(encoding="utf-8")
    assert '"books": l1_scripture.book_table()' in driver


def test_demo_data_is_synthetic():
    text = "".join(path.read_text(encoding="utf-8") for path in (WEB / "demo").glob("*.json"))
    assert "Mariners" not in text and "drive.google.com" not in text and "ts.net" not in text
    assert "example.invalid" in text


def test_the_track_page_knows_every_flag_the_driver_puts_on_a_sentence():
    """A flag the page does not know would break the row (the driver's list is in stage_gate_track)."""
    driver = (ROOT / "tools" / "ops" / "weekly_auto.py").read_text(encoding="utf-8")
    start = driver.index("    def stage_gate_track")
    body = driver[start:driver.index("\n    def ", start + 10)]
    emitted = set(re.findall(r'"(revised|note|speaker|condensed|lag|fixed|unclear|rerendered)"', body))
    assert emitted == {"revised", "note", "speaker", "condensed", "lag", "fixed", "unclear", "rerendered"}
    page = (WEB / "track.mjs").read_text(encoding="utf-8")
    known = set(re.findall(r"(\w+): \[\"", page[page.index("const FLAGS"):page.index("const CHANGED")]))
    assert emitted <= known, emitted - known
    html = (WEB / "track.html").read_text(encoding="utf-8")
    assert 'data-filter="changed" aria-pressed="false" hidden' in html and 'id="previous" hidden' in html, "shown only for a repaired version"
    assert 'f === "changed"' in page and "row.fix.before" in page
    # hearing only the changes is offered only after an earlier version that was heard properly
    assert '["whole_track", "flagged_only"].includes(data.previous.listeningMode)' in page and '"changed_only"' in page


def test_unmarked_items_pass_by_default_and_the_decision_says_so():
    """Only problems are marked on the row pages; the payload names the default so a receipt can tell it apart."""
    track = (WEB / "track.mjs").read_text(encoding="utf-8")
    assert '"data-act": "pass"' not in track and 'mode: "default_approve_unmarked"' in track
    assert 'info.mode === "partial"' in track, "the measured listening requirement still blocks an approval"
    confirm = (WEB / "confirm.mjs").read_text(encoding="utf-8")
    assert '"default_ok"' in confirm and '"not_checked"' not in confirm
    speakers = (WEB / "speakers.mjs").read_text(encoding="utf-8")
    assert "defaultedUnits" in speakers and "两个标签不能是同一位讲员" in speakers
    gate = (WEB / "gate.mjs").read_text(encoding="utf-8")
    assert '"[data-affirm]"' in gate and 'verdict === "approved"' in gate
