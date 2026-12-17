"""apps/review-web: the human review pages (static checks, no browser)."""
import json
from pathlib import Path
import re
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "apps" / "review-web"
sys.path.insert(0, str(ROOT / "tools" / "ops"))
sys.path.insert(0, str(ROOT / "tests"))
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
    assert "需要审核" in gate and "这一步还没有结论" in gate
    assert 'href: "#actions"' in gate and 't("去下结论 ›", "Go to the decision ›")' in gate
    index = (WEB / "index.mjs").read_text(encoding="utf-8")
    assert "需要审核 · ${open.length} 步" in index and 't("去审核 ›", "Open review ›")' in index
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
    known = set(re.findall(r"(\w+): \[t\(\"", page[page.index("const FLAGS"):page.index("const CHANGED")]))
    assert emitted <= known, emitted - known
    html = (WEB / "track.html").read_text(encoding="utf-8")
    assert 'data-filter="changed" aria-pressed="false" hidden' in html and 'id="previous" hidden' in html, "shown only for a repaired version"
    assert 'f === "changed"' in page and "row.fix.before" in page
    # hearing only the changes counts only after an earlier version that was heard properly: the rule is in the
    # state function both sides run, fed with how the earlier version was heard
    fold, events = (WEB / "fold.mjs").read_text(encoding="utf-8"), (WEB / "events.mjs").read_text(encoding="utf-8")
    assert 'table.previousMode === "whole_track" || table.previousMode === "flagged_only"' in fold and '"changed_only"' in fold
    assert "previousMode: (data.previous && data.previous.listeningMode) || null" in events


def test_unmarked_items_pass_by_default_and_the_decision_says_so():
    """Only problems are marked on the row pages; the payload names the default so a receipt can tell it apart."""
    track = (WEB / "track.mjs").read_text(encoding="utf-8")
    assert '"data-act": "pass"' not in track and 'mode: "default_approve_unmarked"' in track
    assert 'blocker.code === "listening_partial"' in track, "the measured listening requirement still blocks an approval"
    assert 'mode: "events"' in track and "listening: info" in track, "with review events the decision carries the shared state back"
    confirm = (WEB / "confirm.mjs").read_text(encoding="utf-8")
    assert '"default_ok"' in confirm and '"not_checked"' not in confirm
    speakers = (WEB / "speakers.mjs").read_text(encoding="utf-8")
    assert "defaultedUnits" in speakers and "两个标签不能是同一位讲员" in speakers
    gate = (WEB / "gate.mjs").read_text(encoding="utf-8")
    assert '"[data-affirm]"' in gate and 'verdict === "approved"' in gate


CJK = re.compile(r"[\u4e00-\u9fff]")


@pytest.mark.parametrize("page", PAGES)
def test_every_chinese_text_in_a_page_has_its_english_next_to_it(page):
    """Chinese is the text in the HTML; English rides on the same element (data-en, data-en-<attribute>)."""
    from html.parser import HTMLParser

    missing = []

    class Page(HTMLParser):
        def __init__(self):
            super().__init__()
            self.open = []

        def handle_starttag(self, tag, attrs):
            have = dict(attrs)
            for name, value in attrs:
                if value and CJK.search(value) and not name.startswith("data-en") and f"data-en-{name}" not in have:
                    missing.append(f"<{tag} {name}>: {value}")
            if tag not in ("meta", "link", "input", "br", "img"):
                self.open.append((tag, have))

        def handle_endtag(self, tag):
            while self.open and self.open.pop()[0] != tag:
                pass

        def handle_data(self, data):
            if CJK.search(data) and self.open and "data-en" not in self.open[-1][1]:
                missing.append(f"<{self.open[-1][0]}>: {data.strip()}")

    html = (WEB / f"{page}.html").read_text(encoding="utf-8")
    Page().feed(html)
    # theme.js writes the palette button in the reviewer's language; everything else carries its own pair
    assert missing == ["<button>: 深色"], missing
    assert 'id="lang-toggle"' in html and 'id="theme-toggle"' in html, "both switches sit in the header of every page"
    for english in re.findall(r'data-en(?:-[a-z-]+)?="([^"]*)"', html):
        assert english.strip() and not CJK.search(english), english


def test_every_chinese_text_in_a_module_is_one_half_of_a_pair():
    """A module never shows Chinese on its own: it is the first half of t(zh, en), so English cannot be forgotten."""
    for module in sorted(WEB.glob("*.mjs")):
        if module.name == "passages.mjs":                    # reads Chinese passage notation; shows nothing
            continue
        lines = module.read_text(encoding="utf-8").split("\n")
        for number, line in enumerate(lines, 1):
            code = "" if line.lstrip().startswith("//") else line.split("//")[0]
            paired = "t(" in code or "t(" in lines[number - 2] or code.lstrip().startswith("+")   # "+": a long pair continued
            assert not CJK.search(code) or paired, f"{module.name}:{number}: {line.strip()}"
    theme = (WEB / "theme.js").read_text(encoding="utf-8")
    assert '"sermon-review-lang"' in theme and "root.dataset.lang = lang" in theme, "the language is chosen before the first paint"
    assert "location.reload()" in theme and "setTimeout" in theme, "switching reloads; a missing module never leaves the page hidden"
    i18n = (WEB / "i18n.mjs").read_text(encoding="utf-8")
    assert 'root.dataset.i18n = "ready"' in i18n
    assert 'html[data-lang="en"]:not([data-i18n="ready"]) body' in (WEB / "review.css").read_text(encoding="utf-8")


def test_wording_does_not_assume_one_reviewer():
    """Several people review. What an earlier reviewer did is never called "yours", and nobody attests to
    having reviewed a track themselves when they only authorize publishing (README.zh.md, 用语)."""
    text = "".join((WEB / name).read_text(encoding="utf-8") for name in ("gate.mjs", "index.mjs", "english.mjs", "track.mjs", "publish.html", "index.html"))
    for phrase in ("你上一版", "你在上一版", "按你的要求", "上一版你的结论", "等你审核", "在等你", "我审过", "Tailscale 身份。", "再请你"):
        assert phrase not in text, phrase
    assert "还没有人审核过" in text and "has not been reviewed by a person yet" in text, "machine output is still named as such"
    assert "不算任何人工批准" in text, "a rehearsal is still labelled"


def test_text_for_reviewers_carries_its_english_from_the_driver_to_the_page():
    """review_gates.T is plain Chinese everywhere except where a page reads it: there `<key>En` sits beside it."""
    import review_gates
    from weekly_auto_helpers import missing_english

    T, text = review_gates.T, review_gates.T("下载", "Downloading")
    assert text == "下载" and isinstance(text, str) and json.dumps({"stage": text}, ensure_ascii=False) == '{"stage": "下载"}'
    assert f"{text}中" == "下载中" and not isinstance(f"{text}", T), "a composed sentence is written as a new pair, never half translated"
    seen = review_gates.with_english({"stage": text, "detail": "report.mp4", "rows": [{"label": T("形态", "Format"), "n": 1}],
                                      "changes": ["/pages/x/…", T("三语 MP3", "MP3s in three languages")], "none": None})
    assert seen == {"stage": "下载", "stageEn": "Downloading", "detail": "report.mp4", "rows": [{"label": "形态", "labelEn": "Format", "n": 1}],
                    "changes": ["/pages/x/…", "三语 MP3"], "changesEn": ["/pages/x/…", "MP3s in three languages"], "none": None}
    assert all(type(value) in (str, list, type(None)) or isinstance(value, str) for value in seen.values())
    # the page reads the twin in English mode and the field itself otherwise
    assert 'from[`${key}En`]' in (WEB / "i18n.mjs").read_text(encoding="utf-8")
    # the demo data shows what the driver sends, so it carries the same twins; a typed reason and the demo attribution are content
    for kind in ["index", *GATE_KINDS]:
        demo = json.loads((WEB / "demo" / f"{kind}.json").read_text(encoding="utf-8"))
        for choice in (demo.get("data") or {}).get("choices") or []:
            if choice["key"] == "speakerId":                 # the options are people's names
                choice["options"] = []
        assert missing_english(demo, allowed={"data.deliverables[].reason"}) == [], kind
    jsonschema = pytest.importorskip("jsonschema")
    for name, twins in (("gate", ["titleEn"]), ("index", [])):
        properties = schema(name)["properties"]
        assert all(twin in properties for twin in twins)
    assert {"stateEn", "stageEn", "detailEn"} <= set(schema("index")["properties"]["worker"]["properties"])
    assert {"titleEn", "summaryEn"} <= set(schema("index")["properties"]["gates"]["items"]["properties"])
    assert {"messageEn", "nextStageEn"} <= set(schema("gate")["properties"]["lastDecision"]["properties"])
    del jsonschema
