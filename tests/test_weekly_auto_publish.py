"""tools/ops/weekly_auto.py after the track reviews: the page configuration, the publish authorization,
the two guarded deployments, the gate and the confirmation.

sfa_publish.py, the fingerprint tool, the alignment tools and the publish gate are replaced; the driver,
the gate store and the page configuration run for real. Nothing here touches a network.
"""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ops"))
import weekly_auto  # noqa: E402
import weekly_auto_publish as wp  # noqa: E402
from test_weekly_auto import BASE, REVIEWER, Notifier, Opener, kickoff_payload, start, submit, trigger  # noqa: E402
from test_weekly_auto_tracks import NAME, TrackRun, approve_track, mark  # noqa: E402
from weekly_auto_helpers import install_voice, missing_english  # noqa: E402

PAGE = "revelation-jesus-will-return-20261122"
ORIGIN = "https://example.invalid"


class PublishRun(TrackRun):
    """Adds the publish tools. `fail` names steps that exit 1 (a `publish` that fails leaves an attempt that is not deployed)."""

    def __init__(self, fail=(), **options):
        super().__init__(**options)
        self.fail, self.order, self.env, self.commands = set(fail), [], {}, {}

    def __call__(self, command, **kwargs):
        script = Path(command[1]).name if len(command) > 1 else ""
        done = lambda code=0, out="", err="": subprocess.CompletedProcess(command, code, stdout=out, stderr=err)
        arg = lambda name: Path(command[command.index(name) + 1])
        line = lambda value: json.dumps(value) + "\n"
        if script == "sfa_publish.py":
            config = json.loads(arg("--config").read_text())
            action = command[4]
            self.order.append(action)
            self.commands[action] = [str(part) for part in command]
            self.env[action] = {key: value for key, value in (kwargs.get("env") or {}).items() if key in ("SFA_RUN_REPORT", "SFA_READING_PDF")}
            pdf_candidate = action == "publish-check" and arg("--snapshot").parent.name.startswith(".stage2-pdf-")
            second_publish = action == "publish" and arg("--snapshot").name.startswith("stage2")
            if (action in self.fail or (pdf_candidate and "reading-pdf-snapshot" in self.fail)
                    or (second_publish and "second-publish" in self.fail)):
                if action == "publish":
                    (arg("--snapshot") / "deployment-attempt-v2.json").write_text(json.dumps({"status": "started"}))
                return done(1, line({"ok": False, "error": "refused"}), f"sfa_publish: {action} refused")
            if action == "preflight":
                return done(out=line({"ok": True, "pageId": config["pageId"], "environment": config["environment"], "origin": ORIGIN,
                                      "locales": config["locales"], "englishSourceJsonSha256": "ab" * 32,
                                      "titleCheck": {"mode": config["titleCheck"]["mode"], "week": 11}, "warnings": []}))
            if action == "assets":
                out = arg("--out")
                for locale in config["locales"]:
                    (out / "releases").mkdir(parents=True, exist_ok=True)
                    (out / "releases" / f"{locale}.json").write_text(json.dumps({"pageId": config["pageId"], "targetLocale": locale}))
                    media = out / "public" / "media" / config["pageId"]
                    media.mkdir(parents=True, exist_ok=True)
                    (media / f"{locale}.mp3").write_bytes(f"mp3 {locale}".encode())
            if action in ("baseline", "stage1", "stage2", "stage-posters"):
                out = arg("--out")
                (out / "public").mkdir(parents=True)
                (out / "public" / "multilingual-v5.json").write_text(json.dumps({"pages": [], "snapshot": out.name}))
                (out / "seal-report.json").write_text(json.dumps({"snapshot": out.name, "sealed": action}))
                if action == "stage2":                       # what the reading PDF is built from
                    (out / "publish-config.json").write_text(json.dumps({"snapshot": str(out)}))
                    for relative in (f"public/content/{PAGE}/zh-Hans.json", f"public/english-reference/{PAGE}.json"):
                        path = out / relative
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text("{}")
            if action == "verify":
                arg("--out").write_text(json.dumps({"status": "pass"}))
            if action == "publish":
                (arg("--snapshot") / "deployment-attempt-v2.json").write_text(json.dumps({"status": "deployed"}))
                return done(out=line({"status": "deployed", "newVersion": f"v-{arg('--snapshot').name}", "baselineVersion": "v0", "catalogSha256": "cd" * 32}))
            if action == "stage-posters":
                files = sorted(str(p.relative_to(arg("--overlay"))) for p in arg("--overlay").rglob("*") if p.is_file())
                return done(out=line({"staged": str(arg("--out")), "changed": ["/" + name for name in files], "posters": 3}))
            if action == "readback":
                files = wp.reading_pdf_paths(config["pageId"])
                if all((arg("--stage2") / "public" / path.lstrip("/")).is_file() for path in files):
                    return done(out=line({"ok": True, "readingPdf": {"status": "verified"}}))
            return done(out=line({"ok": True, "action": action}))
        if script == "run.py" and str(command[2]) == "workflows.dual_pdf.content_json_pdf":
            self.order.append("reading-pdf")
            self.commands.setdefault("reading-pdf", []).append([str(part) for part in command])
            if "reading-pdf" in self.fail:
                return done(1, err="synthetic PDF QA failure")
            out = arg("--out")
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"%PDF-1.4 reading copy")
            qa = out.with_suffix(".qa.json")
            qa.write_text(json.dumps({"status": "pass", "pageCount": 3,
                                      "contentSha256": hashlib.sha256(arg("--content").read_bytes()).hexdigest(),
                                      "englishReferenceSha256": hashlib.sha256(arg("--english-reference").read_bytes()).hexdigest(),
                                      "pdfSha256": hashlib.sha256(out.read_bytes()).hexdigest()}))
            # the real producer prints one indented JSON document, not one line per object (2026-12-06 regression)
            return done(out=json.dumps({"status": "ok", "qaStatus": "pass", "out": str(out), "qa": str(qa)}, indent=2) + "\n")
        if script == "run.py" and str(command[2]).startswith("delivery.posters."):
            module = str(command[2]).split(".")[-1]
            self.order.append(f"poster:{module}")
            self.commands.setdefault(f"poster:{module}", []).append([str(part) for part in command])
            # a head start reads a context file; after the page is live the same tools read the release
            early, rebind = "--context" in command, "--rebind" in command
            if (f"poster:{module}" in self.fail or (early and "poster:early" in self.fail) or (rebind and "poster:rebind" in self.fail)
                    or (module == "artwork" and "poster:first-artwork" in self.fail and not self.count.get("art-refused"))):
                if module == "artwork":
                    self.count["art-refused"] = 1
                return done(1, err=f"{module}: the image model did not answer")
            if module == "announcement_sidecar":
                out, locale, pid = arg("--out"), command[command.index("--locale") + 1], command[command.index("--page-id") + 1]
                side = out / "weekly-announcements-v1.json"
                value = json.loads(side.read_text()) if side.exists() else {"schemaVersion": "tongxing-weekly-announcements-v1", "announcements": []}
                value["announcements"].append({"pageID": pid, "locale": locale, "poster": {"url": f"/posters/{pid}/{locale}-abc.png"}})
                side.write_text(json.dumps(value))
                (out / "posters" / pid).mkdir(parents=True, exist_ok=True)
                (out / "posters" / pid / f"{locale}-abc.png").write_bytes(arg("--poster-file").read_bytes())
                return done(out=line({"sidecar": str(side)}))
            out = arg("--out")
            out.mkdir(parents=True, exist_ok=True)
            if module == "draft_design":
                (out / "poster-design.draft.json").write_text(json.dumps({"draft": True}))
                return done(out=line({"status": "drafted"}))
            if module == "design":
                row = lambda cid, concept, total: {"id": cid, "concept": concept, "primarySubject": "一座城", "anchorTier": "title", "anchorTerm": "再来",
                                                   "total": total, "evidence": [{"textGroupId": "g1", "quote": "一句原文", "tier": "scripture"}]}
                value = {"candidates": [row("c1", "清晨的城门", 11), row("c2", "一条路", 9)],
                         "choice": {"candidateId": "c1", "why": "立足标题", "rejected": {"c2": "只在例子里"}}}
                if rebind:
                    value["draftedBeforePublication"] = {"candidateTextSha256": "ee" * 32, "changedEvidence": [
                        {"textGroupId": "g1", "draftedQuote": "改字之前的一句", "publishedQuote": "一句原文"}] if "reworded" in self.fail else []}
                (out / "poster-design.json").write_text(json.dumps(value, ensure_ascii=False))
                (out / "art-prompt.txt").write_text("draw another gate" if rebind and "poster:other-prompt" in self.fail else "draw a gate")
                return done(out=line({"status": "validated"}))
            if module == "artwork":
                self.count.setdefault("art", 0)
                self.count["art"] += 1
                (out / "art.png").write_bytes(f"art {self.count['art']}".encode())
                (out / "art-prompt.txt").write_text(arg("--prompt").read_text())
                (out / "art-receipt.json").write_text(json.dumps({"status": "complete", "artSha256": f"{self.count['art']:064d}",
                                                                 "composition": {"placement": "low" if self.count["art"] == 2 else "ok"}}))
                return done(out=line({"status": "complete"}))
            if module == "build":
                reviewed = "--visual-reviewed" in command
                (out / "poster-manifest.json").write_text(json.dumps({"art": arg("--art").read_text(), "reviewed": reviewed}))
                for locale in ("zh-Hans", "ko", "es"):
                    (out / locale).mkdir(exist_ok=True)
                    (out / locale / "poster.png").write_bytes(f"poster {locale} {arg('--art').read_text()}".encode())
                    (out / locale / "poster-preview.png").write_bytes(b"preview")
                    (out / locale / "poster-receipt.json").write_text(json.dumps({"status": "complete" if reviewed else "qr_verified_visual_review_pending"}))
                return done(out=line({"status": "complete" if reviewed else "qr_verified_visual_review_pending"}))
        if command[0] == "node":
            out = arg("--out")
            assert not out.exists(), "the fingerprint tool refuses an existing output"
            mode = command[command.index("--mode") + 1]
            out.write_text(json.dumps({"mode": mode, "argv": [str(part) for part in command[2:]]}))
            self.order.append(f"fingerprint:{mode}")
            return done(out=line({"path": str(out), "sha256": hashlib.sha256(out.read_bytes()).hexdigest(), "bytes": 10, "landmarks": 5, "mode": mode}))
        if script == "build_alignment_sidecar.py":
            self.order.append("sidecar")
            self.sidecar = [str(part) for part in command]
            return done()
        if script == "run.py" and "delivery.published_alignment_catalog" in command:
            self.order.append("bind-catalogs")
            return done(out=line({"pageId": PAGE, "catalogs": []}))
        if script == "reseal_snapshot.py":
            self.order.append("reseal")
            (arg("--snapshot") / "seal-report.json").write_text(json.dumps({"sealed": "again"}))
            return done()
        if script == "sfa_publish_gate.py":
            self.order.append("gate")
            self.gate = [str(part) for part in command]
            failed = "gate" in self.fail
            arg("--json-out").write_text(json.dumps({"schemaVersion": "sentence-first-publish-gate-v1", "status": "fail" if failed else "pass",
                                                     "failed": ["zh-Hans.content.hash"] if failed else [], "checks": [
                {"check": "catalog.page", "ok": True, "required": True, "detail": ""},
                {"check": "zh-Hans.content.hash", "ok": not failed, "required": True, "detail": ""}]}))
            return done(1 if failed else 0, err="FAIL zh-Hans.content.hash" if failed else "")
        return super().__call__(command, **kwargs)


@pytest.fixture
def make(tmp_path, monkeypatch):
    monkeypatch.setenv("SFA_CLAUDE_BIN", str(ROOT / "tests" / "fake_claude.py"))
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(tmp_path / "calls.ndjson"))
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "ok")
    # Cohere is the default timeline backend since #1685; the fake run answers its command, and the
    # environment variable keeps the test from depending on what the machine has set
    monkeypatch.setenv("COHERE_PYTHON", sys.executable)

    def build(through="publish", poster=False, **run_options):
        config = json.loads((ROOT / "config" / "weekly-sermon-auto.json").read_text(encoding="utf-8"))
        config["source"]["minBytes"] = 1000
        config["automation"].update(through=through, poster=poster)
        path = tmp_path / "config.json"
        path.write_text(json.dumps(config))
        install_voice(monkeypatch, tmp_path / "ckpt")
        # the kickoff asks whether the voice is on this machine: answer from the test's own folder, not from the home of whoever runs it
        (tmp_path / "artifacts" / "model-routing" / "macbook-tts" / "checkpoint-75d28").mkdir(parents=True, exist_ok=True)
        driver = weekly_auto.Driver(tmp_path, config_path=path, local={"reviewBaseUrl": BASE, "ttsPython": "tts-python", "ttsMlxPython": "tts-mlx-python", "ttsRuntime": str(tmp_path / "ckpt"), "whisperxPython": sys.executable, "coherePython": sys.executable},
                                    run=PublishRun(**run_options), opener=Opener(), notifier=Notifier(), python=sys.executable,
                                    sleep=lambda seconds: None)
        driver.code_root = tmp_path
        return driver
    return build


def to_authorization(driver, rehearsal=False, **kickoff_changes):
    """Everything up to the point where the page waits for the reviewer's authorization."""
    if rehearsal:
        driver.start(trigger(), rehearsal=True, production=NAME)
        driver.advance(NAME)
    else:
        start(driver)
    payload = kickoff_payload(driver, NAME)
    payload["decisions"].update(kickoff_changes.pop("decisions", {}))
    payload.update(kickoff_changes)
    submit(driver, NAME, "l0.decisions", payload, key="a" * 20)
    submit(driver, NAME, "l1.english-review", {"edits": {}, "heardUnitIds": []}, key="b" * 20)
    driver.advance(NAME)
    for locale in ("zh-Hans", "ko", "es"):
        approve_track(driver, locale)
    return driver.advance(NAME)


def decide(driver, gate_id, payload, verdict="approved", key="p" * 20, checks=("metadata", "reviewed", "deployments", "otherPages")):
    gate = driver.store.descriptor(NAME, gate_id, REVIEWER)
    return driver.store.record_decision({
        "schemaVersion": "sermon-review-decision-v1", "gateId": gate_id, "kind": gate["kind"], "production": NAME, "locale": None,
        "revision": gate["revision"], "bindings": gate["bindings"], "verdict": verdict, "checks": {name: verdict == "approved" for name in checks},
        "payload": payload, "note": "" if verdict == "approved" else "先不发", "idempotencyKey": key,
        "client": {"submittedAt": "2026-11-22T07:00:00Z", "userAgent": "t"}}, REVIEWER)


def authorize(driver, **kwargs):
    data = driver.store.descriptor(NAME, "l4.publish.authorization", REVIEWER)["data"]
    return decide(driver, "l4.publish.authorization", {"intentId": data["intent"]["id"], "pageId": data["intent"]["pageId"],
                                                       "environment": data["intent"]["environment"],
                                                       "authorizedDeployments": [d["n"] for d in data["deployments"]]}, **kwargs)


def publish_calls(driver):
    return [name for name in driver.run_command.order if name == "publish"]


def test_after_the_track_reviews_the_page_is_prepared_and_nothing_is_deployed_before_the_authorization(make, tmp_path):
    driver = make()
    record = to_authorization(driver)
    stages = {name: s["state"] for name, s in record["stages"].items()}
    assert stages["gate.publish"] == "done" and stages["wait.publish"] == "waiting" and "l4.deploy1" not in stages
    run = driver.run_command
    assert run.order == ["validate", "preflight", "assets", "fingerprint:precompute", "fingerprint:bind", "fingerprint:bind", "fingerprint:bind",
                         "baseline", "stage1", "publish-check"] and publish_calls(driver) == []
    pub = tmp_path / "artifacts" / "sentence-first-agent" / f"{NAME}-publish"
    page = json.loads((pub / "page-config.json").read_text())
    assert (page["pageId"], page["environment"], page["locales"], page["speakers"]) == (PAGE, "production", ["zh-Hans", "ko", "es"], "Eric Geiger")
    assert page["meta"]["ko"]["scripture"] == "요한계시록 19:11-21:8" and page["meta"]["zh-Hans"]["title"] == "耶稣必再来"
    assert page["runs"]["es"] == f"{NAME}-es" and page["verdict"].endswith(f"{NAME}-review/human-review-verdict.json")
    assert page["titleCheck"]["mode"] == "approved_exception" and REVIEWER["name"] in page["titleCheck"]["approvedBy"]
    assert page["sentences"] == 7 and page["source"]["window"]["end"] == 26.0
    intent = json.loads((pub / "publish-intent.json").read_text())
    assert [row["deliver"] for row in intent["deliverables"]] == [True, True, True, True, True, False, False]
    assert "还没有接到自动流程" in intent["deliverables"][5]["reason"] and "赞踩和收听统计不可用" in intent["deliverables"][6]["reason"]
    gate = driver.store.descriptor(NAME, "l4.publish.authorization", REVIEWER)
    assert gate["state"] == "open" and gate["kind"] == "publish"
    assert set(gate["bindings"]) == {"publishIntentId", "stage1SealSha256", "release.zh-Hans", "release.ko", "release.es", "humanReviewVerdictSha256",
                                     "upstreamLateOpinionsSha256"}
    assert gate["data"]["lateOpinions"] == [], "nothing reached an approved step after its approval"
    data = gate["data"]
    assert data["intent"]["pageId"] == PAGE and data["intent"]["origin"] == ORIGIN and [d["n"] for d in data["deployments"]] == [1, 2]
    assert not data["deployments"][0]["touchesOtherPages"] and data["deployments"][1]["touchesOtherPages"]
    assert f"/alignment/{PAGE}.json" in data["deployments"][1]["changes"] and f"/english-reference/{PAGE}.json" in data["deployments"][1]["changes"]
    assert set(wp.reading_pdf_paths(PAGE)) <= set(data["deployments"][1]["changes"])
    assert [item["key"] for item in data["preconditions"]] == ["english", "reviews", "preflight", "publishCheck", "devGate", "concurrency"]
    assert [item["ok"] for item in data["preconditions"]] == [True, True, True, True, None, None], "what was not checked says so"
    assert data["page"]["locales"][2]["url"] == f"{ORIGIN}/pages/{PAGE}/es/index.html"
    assert any("研读手册条目" in text for text in data["afterPublish"]) and any("统计目录" in text for text in data["afterPublish"])
    assert driver.notifier().titles()[-1] == "[同行] 待授权 · 发布"
    # the fingerprint binds the MP3 that will be published, on the exact window of the page
    bound = json.loads((pub / "alignment" / "index-ko.json").read_text())["argv"]
    assert bound[bound.index("--track") + 1].endswith(f"assets/public/media/{PAGE}/ko.mp3") and bound[bound.index("--end") + 1] == "26.0"


def test_an_authorization_makes_exactly_the_two_deployments_then_the_gate_then_the_confirmation(make, tmp_path):
    driver = make()
    to_authorization(driver)
    authorize(driver)
    record = driver.advance(NAME)
    run = driver.run_command
    after = run.order[run.order.index("publish-check") + 1:]
    assert after == ["publish", "verify", "stage2", "sidecar", "bind-catalogs", "reseal", "publish-check",
                     "reading-pdf", "reseal", "publish-check", "publish", "readback", "gate"], \
        "the seal is made again after the catalogs and the reading PDF were bound, and before the second deployment"
    assert "--with-english" in run.commands["stage2"] and "--require-english-reference" in run.commands["publish-check"]
    assert "--require-alignment" in run.gate and run.gate[run.gate.index("--origin") + 1] == ORIGIN and "--require-guide" not in run.gate
    assert run.sidecar.count("--index") == 3 and "--write" in run.sidecar
    assert run.env["readback"] == {}, "a production readback keeps its report and reading-PDF export"
    pub = tmp_path / "artifacts" / "sentence-first-agent" / f"{NAME}-publish"
    granted = json.loads((tmp_path / "artifacts" / "weekly-auto" / NAME / "publish-authorization.json").read_text())
    assert granted["humanApproval"] is True and granted["authorizedDeployments"] == [1, 2] and granted["authorizedBy"] == REVIEWER
    intent = json.loads((pub / "publish-intent.json").read_text())
    assert granted["readingPdfPaths"] == list(wp.reading_pdf_paths(PAGE))
    assert intent["deployments"]["1"]["newVersion"] == "v-stage1" and intent["deployments"]["2"]["snapshot"] == "stage2-with-reading-pdf"
    assert intent["gate"]["path"] == "publish-gate.json"
    for path in wp.reading_pdf_paths(PAGE):
        assert not (pub / "stage2" / "public" / path.lstrip("/")).exists()
        assert (pub / "stage2-with-reading-pdf" / "public" / path.lstrip("/")).is_file()
    assert record["stages"]["gate.confirm"]["state"] == "done" and record["stages"]["wait.confirm"]["state"] == "waiting"
    confirm = driver.store.descriptor(NAME, "l4.device-confirm", REVIEWER)
    assert confirm["state"] == "open" and confirm["data"]["pageId"] == PAGE and len(confirm["data"]["locales"]) == 3
    assert len(confirm["data"]["notDelivered"]) == 2 and "没有做浏览器自动检查" in confirm["data"]["published"]["smoke"]
    assert missing_english(confirm) == [] and "not in the automatic flow yet" in confirm["data"]["notDeliveredEn"][0]
    assert driver.notifier().titles()[-2:] == ["[同行] 已生效 · 发布", "[同行] 已发布 · 请在手机上确认"]
    # the reviewer looks at the page on a device: only then is the production complete
    decide(driver, "l4.device-confirm", {"pageId": PAGE, "locales": {}}, key="q" * 20, checks=("thisDevice",))
    record = driver.advance(NAME)
    assert record["state"] == "published" and record["stages"]["handoff"]["state"] == "done"
    receipt = json.loads((tmp_path / "artifacts" / "weekly-auto" / NAME / "device-confirmation.json").read_text())
    assert receipt["humanApproval"] is True and "不是现场验收" in receipt["scope"]
    assert driver.notifier().titles()[-1] == "[同行] 完成 · 耶稣必再来" and publish_calls(driver) == ["publish", "publish"]
    driver.advance(NAME)
    assert publish_calls(driver) == ["publish", "publish"], "a later run deploys nothing again"


def test_not_now_deploys_nothing(make, tmp_path):
    driver = make()
    to_authorization(driver)
    authorize(driver, verdict="changes_requested")
    record = driver.advance(NAME)
    assert publish_calls(driver) == [] and record["stages"]["wait.publish"]["state"] == "waiting"
    assert not (tmp_path / "artifacts" / "weekly-auto" / NAME / "publish-authorization.json").exists()


@pytest.mark.parametrize("failure", ["reading-pdf", "reading-pdf-snapshot"])
def test_pdf_failure_publishes_the_core_page_and_keeps_a_local_retry(make, tmp_path, monkeypatch, failure):
    driver = make(fail={failure})
    to_authorization(driver)
    authorize(driver)
    record = driver.advance(NAME)
    folder = driver.publish_dir(record)
    assert record["stages"]["l4.deploy2"]["state"] == "done"
    assert record["stages"]["wait.confirm"]["state"] == "waiting"
    assert json.loads((folder / wp.READING_PDF_RESULT).read_text())["status"] == "failed"
    selection = (folder / wp.SECOND_DEPLOYMENT).read_bytes()
    assert json.loads(selection)["snapshot"] == "stage2"
    assert "阅读版 PDF" in driver.store.descriptor(NAME, "l4.device-confirm", REVIEWER)["data"]["notDelivered"][-1]

    driver.run_command.fail.clear()
    monkeypatch.setattr(weekly_auto, "SUPPORT", tmp_path / "support")
    monkeypatch.setattr(weekly_auto, "Driver", lambda *args, **kwargs: driver)
    assert weekly_auto.main(["--work-root", str(tmp_path), "retry-reading-pdf", "--production", NAME]) == 0
    assert json.loads((folder / wp.READING_PDF_RESULT).read_text())["status"] == "ready"
    assert (folder / wp.SECOND_DEPLOYMENT).read_bytes() == selection
    for path in wp.reading_pdf_paths(PAGE):
        assert (folder / "reading-pdf" / "overlay" / path.lstrip("/")).is_file()
        assert not (folder / "stage2" / "public" / path.lstrip("/")).exists()
    assert publish_calls(driver) == ["publish", "publish"]


def test_unknown_second_deployment_with_pdf_does_not_fall_back_and_publish_again(make):
    driver = make(fail={"second-publish"})
    to_authorization(driver)
    authorize(driver)
    first = driver.advance(NAME)
    assert first["stages"]["l4.deploy2"]["state"] == "failed"
    driver.run_command.fail.clear()
    folder = driver.publish_dir(first)
    (folder / wp.SECOND_DEPLOYMENT).unlink()
    (folder / wp.READING_PDF_RESULT).unlink()
    result = driver.advance(NAME, retry=True)
    assert result["stages"]["l4.deploy2"]["errorClass"] == "unknown_outcome"
    assert publish_calls(driver) == ["publish", "publish"]


def test_an_authorization_for_files_that_changed_since_is_thrown_out_and_asked_again(make, tmp_path):
    driver = make()
    to_authorization(driver)
    first = authorize(driver)
    pub = tmp_path / "artifacts" / "sentence-first-agent" / f"{NAME}-publish"
    (pub / "stage1" / "seal-report.json").write_text(json.dumps({"sealed": "something else"}))
    record = driver.advance(NAME)
    assert driver.store.outcome(NAME, "l4.publish.authorization", first["decisionId"])["outcome"] == "rejected_stale"
    assert publish_calls(driver) == [] and driver.store.descriptor(NAME, "l4.publish.authorization", REVIEWER)["revision"] == 2
    assert record["stages"]["wait.publish"]["state"] == "waiting"


def test_a_deployment_that_did_not_end_as_deployed_is_never_tried_again(make, tmp_path):
    driver = make(fail={"publish"})
    to_authorization(driver)
    authorize(driver)
    record = driver.advance(NAME)
    assert record["stages"]["l4.deploy1"]["state"] == "failed" and record["state"] == "blocked" and publish_calls(driver) == ["publish"]
    driver.run_command.fail = set()
    record = driver.advance(NAME, retry=True)
    stage = record["stages"]["l4.deploy1"]
    assert stage["state"] == "failed" and stage["errorClass"] == "unknown_outcome" and "不要重试" in stage["message"]
    assert publish_calls(driver) == ["publish"], "the attempt on disk is for a person to reconcile"


def test_a_gate_that_fails_stops_before_the_confirmation_and_says_which_checks(make, tmp_path):
    driver = make(fail={"gate"})
    to_authorization(driver)
    authorize(driver)
    record = driver.advance(NAME)
    stage = record["stages"]["l4.gate"]
    assert stage["state"] == "failed" and stage["errorClass"] == "gate" and "zh-Hans.content.hash" in stage["message"]
    assert "gate.confirm" not in record["stages"] and driver.notifier().titles()[-1] == f"[同行] 发布门禁没过 · {PAGE}"


def test_a_rehearsal_never_reaches_the_publish_stages(make, tmp_path):
    driver = make()
    record = to_authorization(driver, rehearsal=True)
    assert record["state"] == "rehearsal_complete" and not any(name.startswith(("l4.", "gate.publish")) for name in record["stages"])
    assert driver.run_command.order == [] and not (tmp_path / "artifacts" / "sentence-first-agent" / f"{NAME}-publish").exists()


def test_no_page_was_asked_for_so_none_is_prepared(make, tmp_path):
    driver = make()
    record = to_authorization(driver, decisions={"publish": "none"})
    assert record["state"] == "tracks_ready" and driver.run_command.order == []


def test_an_independent_track_or_an_unticked_alignment_publishes_without_alignment(make, tmp_path):
    driver = make()
    payload_change = [{"n": n, "deliver": n != 5, "reason": "本周不做现场对齐" if n == 5 else None} for n in range(1, 8)]
    to_authorization(driver, deliverables=payload_change)
    assert not [name for name in driver.run_command.order if name.startswith("fingerprint")]
    data = driver.store.descriptor(NAME, "l4.publish.authorization", REVIEWER)["data"]
    assert data["deliverables"][4] == {"n": 5, "label": data["deliverables"][4]["label"], "deliver": False, "state": "ready",
                                       "evidence": wp.EVIDENCE[5], "reason": "本周不做现场对齐",       # a reason someone typed has no English
                                       "labelEn": "Live alignment (sidecar + per-language fingerprint index)", "evidenceEn": wp.EVIDENCE[5].en}
    assert missing_english(data, allowed={"deliverables[].reason"}) == []
    assert not any("alignment" in change for change in data["deployments"][1]["changes"])
    authorize(driver)
    driver.advance(NAME)
    order = driver.run_command.order
    assert "sidecar" not in order and "--require-alignment" not in driver.run_command.gate
    assert order.count("reseal") == 1, "only the reading PDF reseals the snapshot when alignment is not delivered"


def test_the_dev_site_gets_no_report_or_reading_pdf_export(make, tmp_path):
    driver = make()
    to_authorization(driver, decisions={"publish": "dev_review"})
    page = json.loads((tmp_path / "artifacts" / "sentence-first-agent" / f"{NAME}-publish" / "page-config.json").read_text())
    assert page["environment"] == "dev"
    authorize(driver)
    driver.advance(NAME)
    assert driver.run_command.env["readback"] == {"SFA_RUN_REPORT": "0", "SFA_READING_PDF": "0"}


def test_a_sermon_no_title_source_knows_waits_at_the_page_configuration_instead_of_failing(make, tmp_path):
    """The kickoff named an English title that the title table does not have, and nobody has filled in the
    week's title record: the series and the passage are unknown. The page waits for them (tests/test_weekly_auto_title.py
    covers filling them in); it used to fail here and need a commit to the title table and a retry."""
    driver = make()
    start(driver)
    payload = kickoff_payload(driver, NAME)
    payload["title"]["english"] = "A message that is in no table"
    submit(driver, NAME, "l0.decisions", payload, key="a" * 20)
    submit(driver, NAME, "l1.english-review", {"edits": {}, "heardUnitIds": []}, key="b" * 20)
    driver.advance(NAME)
    for locale in ("zh-Hans", "ko", "es"):
        approve_track(driver, locale)
    record = driver.advance(NAME)
    stage = record["stages"]["l4.config"]
    assert stage["state"] == "waiting" and stage["waitingOn"] == "sermon title" and record["state"] == "running"
    assert record["worker"]["detail"] == "页面还缺：经文、系列键、中文系列名、韩语系列名、西班牙语系列名"
    assert driver.run_command.order == [] and not (tmp_path / "artifacts" / "sentence-first-agent" / f"{NAME}-publish" / "page-config.json").exists()


@pytest.mark.parametrize("short, expected", [
    ("启 21:9–21", {"zh-Hans": "启示录 21:9–21", "ko": "요한계시록 21:9-21", "es": "Apocalipsis 21:9-21"}),
    ("启 14", {"zh-Hans": "启示录 14", "ko": "요한계시록 14", "es": "Apocalipsis 14"}),
    ("林前 13:1–13", {"zh-Hans": "哥林多前书 13:1–13", "ko": "고린도전서 13:1-13", "es": "1 Corintios 13:1-13"}),
])
def test_scripture_is_written_the_way_each_language_writes_it(short, expected):
    assert wp.scripture_names(short) == expected


def test_what_a_page_cannot_be_built_from_says_what_is_missing():
    assert len(wp.BOOKS) == 66 and len({book["es"] for book in wp.BOOKS.values()}) == 66
    with pytest.raises(wp.PageError, match="认不出书卷"):
        wp.scripture_names("某书 1:1")
    with pytest.raises(wp.PageError, match="认不出书卷"):
        wp.scripture_names(None)
    assert wp.page_id("revelation-comfort-and-hope", "Jesus will make all things new", "2026-11-29") == "revelation-jesus-will-make-all-things-new-20261129"
    assert wp.page_id(None, "Hope & Joy!", "2026-12-06") == "sermon-hope-joy-20261206"
    with pytest.raises(wp.PageError):
        wp.page_id("x", "", "2026-12-06")


def test_the_generated_page_configuration_is_what_was_written_by_hand_for_the_last_published_page():
    old = json.loads((ROOT / "experiments" / "sentence-first-agent" / "pages" / f"{PAGE}.json").read_text(encoding="utf-8"))
    table = (ROOT / "docs" / "series-sermon-titles.zh.md").read_text(encoding="utf-8")
    kickoff = {"decisions": {"locales": ["zh-Hans", "ko", "es"], "sync": "synced"}, "decisionId": "d-1",
               "title": {"english": "Jesus will return", "format": "title_only", "titles": {locale: old["meta"][locale]["title"] for locale in wp.LOCALES}}}
    new = wp.page_config(production="20261121-jesus-will-return", environment="production", kickoff=kickoff, section=wp.title_section(table, "Jesus will return"),
                         series={locale: old["meta"][locale]["series"] for locale in wp.LOCALES}, speaker="Eric Geiger", sunday="2026-11-22",
                         source_url=old["source"]["url"], window_end=old["source"]["window"]["end"], sentences=old["sentences"], reviewer="Jony",
                         basis="Claude Code CLI Opus 2.1.325 translation with an independent Opus audit")
    # The current Spanish preflight requires an explicit listening-review label.
    assert new["meta"]["es"]["badge"] == "Sermón del domingo · Voz sintetizada por IA · Revisión de escucha"
    old["meta"]["es"]["badge"] = new["meta"]["es"]["badge"]
    assert {key for key in set(old) | set(new) if old.get(key) != new.get(key)} == {"titleCheck"}
    assert new["titleCheck"]["publishedTitles"] == old["titleCheck"]["publishedTitles"] and new["titleCheck"]["seriesKey"] == "revelation-comfort-and-hope"
    import jsonschema
    jsonschema.validate(new, json.loads((ROOT / "experiments" / "sentence-first-agent" / "pages" / "page-config.schema.json").read_text(encoding="utf-8")))
    series_first = wp.page_config(production="p", environment="dev", kickoff={**kickoff, "title": {**kickoff["title"], "format": "series_dot_title"}},
                                  section=wp.title_section(table, "Jesus will return"), series={locale: old["meta"][locale]["series"] for locale in wp.LOCALES},
                                  speaker="Eric Geiger", sunday="2026-11-22", source_url=old["source"]["url"], window_end=10.0, sentences=3, reviewer="r", basis="b")
    assert series_first["titleCheck"] == {"englishTitle": "Jesus will return", "seriesKey": "revelation-comfort-and-hope", "mode": "table"}
    assert series_first["title"] == "启示录：耶稣带来的安慰与盼望 · 耶稣必再来"


# ---------------------------------------------------------------- posters

def to_poster_review(make, **options):
    driver = make(poster=True, **options)
    to_authorization(driver)
    authorize(driver)
    return driver, driver.advance(NAME)


def poster_decision(driver, verdict="approved", key="r" * 20, **payload):
    data = driver.store.descriptor(NAME, "l4.poster", REVIEWER)["data"]
    return decide(driver, "l4.poster", {"pageId": data["pageId"], "round": data["round"], **payload}, verdict=verdict, key=key, checks=("looked", "upload"))


def poster_calls(driver):
    return [name for name in driver.run_command.order if name.startswith("poster:")]


def test_the_concept_and_artwork_are_made_while_the_tracks_wait_and_composed_once_the_page_is_live(make, tmp_path):
    driver, record = to_poster_review(make)
    stages = {name: s["state"] for name, s in record["stages"].items()}
    assert stages["gate.confirm"] == "done" and stages["gate.poster"] == "done" and stages["wait.poster"] == "waiting" and "poster.publish" not in stages
    order, listed = driver.run_command.order, driver.stage_list(record)
    # the head start sits in the one place the machine is idle: every track voiced, waiting for its reviewers
    assert listed[listed.index("wait.tracks") - 2:listed.index("wait.tracks")] == ["poster.early_design", "poster.early_artwork"]
    assert listed.index("gate.track.es") < listed.index("poster.early_design") and stages["poster.early_artwork"] == "done"
    ahead = ["poster:draft_design", "poster:design", "poster:artwork", "poster:artwork"]
    assert order[order.index("poster:draft_design"):order.index("poster:draft_design") + 4] == ahead
    assert order.index("poster:artwork") < order.index("validate"), "drawn before anything of the page is prepared"
    # once the page is live the concept is only checked against the published transcript; nothing is drafted or drawn again
    assert order[order.index("gate") + 1:] == ["poster:design", "poster:build", "poster:build"]
    drafted, checked = driver.run_command.commands["poster:draft_design"], driver.run_command.commands["poster:design"]
    assert len(drafted) == 1 and "--context" in drafted[0] and "--release" not in drafted[0]
    assert "--context" in checked[0] and "--rebind" in checked[1] and checked[1][checked[1].index("--release") + 1].endswith("-publish/stage2")
    early = tmp_path / "artifacts" / "sentence-first-agent" / f"{NAME}-poster" / "round-1" / "early"
    context = json.loads((early / "context.json").read_text())
    assert context["basis"] == "pre_publication_candidate" and context["pageId"] == PAGE and context["locale"] == "zh-Hans"
    assert context["title"] == driver.page(record)["meta"]["zh-Hans"]["title"] and context["scripture"] == driver.page(record)["meta"]["zh-Hans"]["scripture"]
    run = tmp_path / "artifacts" / "sentence-first-agent" / f"{NAME}-zh"
    sentences = [json.loads(line) for line in (run / "sentences.jsonl").read_text().splitlines()]
    assert list(context["cues"]) == ["translation-" + row["sourceUnitId"] for row in sentences] and all(context["cues"].values())
    english = json.loads((tmp_path / "artifacts" / "sentence-first-agent" / f"{NAME}-source" / "layer1" / "english-source.json").read_text())
    assert context["sourceIdentitySha256"] == weekly_auto.json_sha(english), "the identity the catalog will carry for this page"
    assert record["poster"]["early"]["state"] == "used" and record["poster"]["early"]["changedEvidence"] == []
    assert publish_calls(driver) == ["publish", "publish"], "the posters are not uploaded yet"
    assert driver.notifier().titles()[-2:] == ["[同行] 已发布 · 请在手机上确认", "[同行] 待选 · 海报"]
    gate = driver.store.descriptor(NAME, "l4.poster", REVIEWER)
    data = gate["data"]
    assert missing_english(gate) == [] and data["candidates"][0]["labelEn"] == "No. 1" and "<hash>" in data["upload"]["filesEn"][0]
    assert gate["kind"] == "poster" and set(gate["bindings"]) == {"pageId", "catalogSha256", "candidate.a1", "candidate.a2"}
    assert data["round"] == 1 and data["design"]["chosen"]["concept"] == "清晨的城门" and data["design"]["others"][0]["rejected"] == "只在例子里"
    assert data["design"]["draftedBeforePublication"] is True and "draftedQuote" not in data["design"]["chosen"]["evidence"][0]
    assert [c["id"] for c in data["candidates"]] == ["a1", "a2"] and data["candidates"][0]["lint"]["ok"] and not data["candidates"][1]["lint"]["ok"]
    assert all(c["qrOk"] for c in data["candidates"]) and data["candidates"][1]["locales"][2]["preview"] == "round-1/a2/render/es/poster-preview.png"
    assert driver.store.asset(NAME, "l4.poster", "round-1/a1/render/ko/poster-preview.png").read_bytes() == b"preview"
    assert f"/posters/{PAGE}/zh-Hans-<哈希>.png" in data["upload"]["files"] and "不会发到聊天或邮件" in data["upload"]["note"]
    build = driver.run_command.commands["poster:build"][0]
    assert "--visual-reviewed" not in build and build[build.index("--origin") + 1] == ORIGIN and "--non-production-proof" not in build


def test_approving_one_poster_uploads_it_once_with_the_reviewer_on_the_receipt(make, tmp_path):
    driver, _ = to_poster_review(make)
    poster_decision(driver, choice="a2", artSha256="x")
    record = driver.advance(NAME)
    order = driver.run_command.order
    tail = order[order.index("poster:build") + 2:]
    assert tail == ["poster:build", "baseline", "poster:announcement_sidecar", "poster:announcement_sidecar", "poster:announcement_sidecar",
                    "stage-posters", "publish-check", "publish", "readback-posters"]
    reviewed = driver.run_command.commands["poster:build"][-1]
    assert "--visual-reviewed" in reviewed and REVIEWER["name"] in reviewed[reviewed.index("--visual-reviewer") + 1] and "/a2/" in reviewed[reviewed.index("--art") + 1]
    assert "--require-announcements" in driver.run_command.commands["publish-check"]
    assert record["poster"]["state"] == "uploaded" and record["poster"]["choice"] == "a2" and len(record["poster"]["deployment"]["files"]) == 4
    approval = json.loads((tmp_path / "artifacts" / "weekly-auto" / NAME / "poster-approval.json").read_text())
    assert approval["humanApproval"] is True and approval["approvedBy"] == REVIEWER and "instruction to upload" in approval["uploadInstruction"]
    assert publish_calls(driver) == ["publish"] * 3 and record["stages"]["wait.confirm"]["state"] == "waiting"
    decide(driver, "l4.device-confirm", {"pageId": PAGE, "locales": {}}, key="q" * 20, checks=("thisDevice",))
    assert driver.advance(NAME)["state"] == "published"
    driver.advance(NAME)
    assert publish_calls(driver) == ["publish"] * 3


def test_none_of_them_draws_again_with_the_same_design_and_asks_again(make, tmp_path):
    driver, _ = to_poster_review(make)
    poster_decision(driver, verdict="changes_requested", next="redraw")
    record = driver.advance(NAME)
    assert record["poster"]["round"] == 2 and poster_calls(driver).count("poster:draft_design") == 1 and poster_calls(driver).count("poster:artwork") == 4
    assert poster_calls(driver).count("poster:design") == 2, "a redraw keeps the checked concept"
    gate = driver.store.descriptor(NAME, "l4.poster", REVIEWER)
    assert gate["revision"] == 2 and gate["data"]["round"] == 2 and gate["data"]["candidates"][0]["locales"][0]["poster"].startswith("round-2/a1/")
    assert publish_calls(driver) == ["publish", "publish"]
    poster_decision(driver, verdict="changes_requested", next="redesign", key="s" * 20)
    record = driver.advance(NAME)
    assert record["poster"]["round"] == 3 and poster_calls(driver).count("poster:draft_design") == 2
    assert "--release" in driver.run_command.commands["poster:draft_design"][1], "a new concept after the page is live is drafted from the published transcript"
    poster_decision(driver, verdict="changes_requested", next="redraw", key="t" * 20)
    record = driver.advance(NAME)
    assert record["poster"]["state"] == "failed" and "3 轮" in record["poster"]["message"] and record["stages"]["wait.confirm"]["state"] == "waiting"


def test_no_poster_this_week_uploads_nothing_and_the_page_goes_on(make, tmp_path):
    driver, _ = to_poster_review(make)
    poster_decision(driver, verdict="changes_requested", next="skip")
    record = driver.advance(NAME)
    assert record["poster"]["state"] == "skipped" and publish_calls(driver) == ["publish", "publish"]
    assert record["stages"]["poster.publish"]["state"] == "done" and record["stages"]["wait.confirm"]["state"] == "waiting"
    assert not (tmp_path / "artifacts" / "weekly-auto" / NAME / "poster-approval.json").exists()


def test_a_poster_that_cannot_be_drawn_is_announced_and_does_not_hold_the_page(make, tmp_path):
    driver, record = to_poster_review(make, fail={"poster:artwork"})
    assert record["state"] != "blocked" and record["poster"]["state"] == "failed" and record["poster"]["stage"] == "海报主视觉"
    assert record["stages"]["wait.confirm"]["state"] == "waiting" and "l4.poster" not in [g["gateId"] for g in driver.store.gates(NAME)]
    assert driver.notifier().titles()[-1] == f"[同行] 海报没有做成 · {PAGE}" and publish_calls(driver) == ["publish", "publish"]
    decide(driver, "l4.device-confirm", {"pageId": PAGE, "locales": {}}, key="q" * 20, checks=("thisDevice",))
    assert driver.advance(NAME)["state"] == "published"


def test_a_sentence_reworded_in_review_is_shown_with_both_wordings(make, tmp_path):
    driver, record = to_poster_review(make, fail={"reworded"})
    design = driver.store.descriptor(NAME, "l4.poster", REVIEWER)["data"]["design"]
    assert design["draftedBeforePublication"] is True and design["chosen"]["evidence"][0] == {
        "textGroupId": "g1", "quote": "一句原文", "tier": "scripture", "draftedQuote": "改字之前的一句"}
    assert record["poster"]["early"] == {**record["poster"]["early"], "state": "used", "changedEvidence": ["g1"]}


def test_a_head_start_that_cannot_be_drafted_says_nothing_and_the_poster_is_made_from_the_live_page(make, tmp_path):
    driver, record = to_poster_review(make, fail={"poster:early"})
    assert record["poster"]["state"] == "running" and record["poster"]["early"]["state"] == "failed" and record["poster"]["early"]["stage"] == "海报设计（提前）"
    assert not any("海报" in title and "没有做成" in title for title in driver.notifier().titles())
    order = driver.run_command.order
    assert order[order.index("gate") + 1:] == ["poster:draft_design", "poster:design", "poster:artwork", "poster:artwork", "poster:build", "poster:build"]
    assert "--release" in driver.run_command.commands["poster:draft_design"][-1]
    design = driver.store.descriptor(NAME, "l4.poster", REVIEWER)["data"]["design"]
    assert design["draftedBeforePublication"] is False and record["stages"]["wait.poster"]["state"] == "waiting"
    events = [json.loads(line)["event"] for line in (tmp_path / "artifacts" / "weekly-auto" / NAME / "events.ndjson").read_text().splitlines()]
    assert events.count("poster.early_failed") == 1


@pytest.mark.parametrize("why", ["poster:rebind", "poster:other-prompt"])
def test_a_head_start_that_no_longer_fits_the_published_page_is_set_aside_and_made_again(make, tmp_path, why):
    driver, record = to_poster_review(make, fail={why})
    assert record["poster"]["state"] == "running" and record["poster"]["early"]["state"] == "discarded"
    order = driver.run_command.order
    assert order[order.index("gate") + 1:] == ["poster:design", "poster:draft_design", "poster:design", "poster:artwork", "poster:artwork", "poster:build", "poster:build"]
    folder = tmp_path / "artifacts" / "sentence-first-agent" / f"{NAME}-poster" / "round-1"
    # what was drawn from the dropped concept is kept as evidence and is not a candidate
    assert sorted(path.name for path in (folder / "early" / "unused-art").iterdir()) == ["a1", "a2"]
    assert (folder / "early" / "unused-art" / "a1" / "art.png").read_bytes() == b"art 1" and (folder / "a1" / "art" / "art.png").read_bytes() == b"art 3"
    data = driver.store.descriptor(NAME, "l4.poster", REVIEWER)["data"]
    assert data["design"]["draftedBeforePublication"] is False and [c["id"] for c in data["candidates"]] == ["a1", "a2"]
    assert not any("没有做成" in title for title in driver.notifier().titles())


def test_artwork_that_failed_ahead_is_tried_once_more_with_the_checked_concept(make, tmp_path):
    driver, record = to_poster_review(make, fail={"poster:first-artwork"})
    assert record["poster"]["early"]["state"] == "used" and record["poster"]["state"] == "running"
    order = driver.run_command.order
    assert order[order.index("gate") + 1:] == ["poster:design", "poster:artwork", "poster:artwork", "poster:build", "poster:build"]
    assert poster_calls(driver).count("poster:draft_design") == 1 and record["stages"]["wait.poster"]["state"] == "waiting"


def test_a_production_already_past_its_track_reviews_gets_no_head_start(make, tmp_path):
    driver = make()
    to_authorization(driver)
    driver.config["automation"]["poster"] = True              # posters are turned on (or this code installed) after the tracks were approved
    authorize(driver)
    record = driver.advance(NAME)
    assert record["stages"]["poster.early_design"]["state"] == "done" and record["poster"]["early"] == {"state": "running"}
    order = driver.run_command.order
    assert order[order.index("gate") + 1:] == ["poster:draft_design", "poster:design", "poster:artwork", "poster:artwork", "poster:build", "poster:build"]
    assert "--release" in driver.run_command.commands["poster:draft_design"][0] and record["stages"]["wait.poster"]["state"] == "waiting"


def test_posters_are_off_unless_the_configuration_turns_them_on(make, tmp_path):
    driver = make()
    to_authorization(driver)
    authorize(driver)
    record = driver.advance(NAME)
    assert poster_calls(driver) == [] and not any(name.startswith("poster.") for name in record["stages"])


def test_only_this_pages_poster_files_can_be_staged_and_other_announcements_stay(tmp_path, monkeypatch):
    sys.path.insert(0, str(ROOT / "experiments" / "sentence-first-agent"))
    sfa_publish = pytest.importorskip("sfa_publish")
    from types import SimpleNamespace
    cfg = SimpleNamespace(page_id=PAGE)
    base, overlay = tmp_path / "base", tmp_path / "overlay"
    (base / "public").mkdir(parents=True)
    other = {"pageID": "another-page", "locale": "ko", "poster": {"url": "/posters/another-page/ko-1.png"}}
    (base / "public" / "weekly-announcements-v1.json").write_text(json.dumps({"announcements": [other]}))
    (overlay / "posters" / PAGE).mkdir(parents=True)
    (overlay / "posters" / PAGE / "zh-Hans-abc.png").write_bytes(b"png")
    (overlay / "announcement-binding-receipts").mkdir()
    (overlay / "announcement-binding-receipts" / f"{PAGE}-zh-Hans.json").write_text("{}")
    mine = {"pageID": PAGE, "locale": "zh-Hans", "poster": {"url": f"/posters/{PAGE}/zh-Hans-abc.png"}}
    (overlay / "weekly-announcements-v1.json").write_text(json.dumps({"announcements": [other, mine]}))
    staged = {}
    monkeypatch.setattr(sfa_publish, "stage", lambda cfg, base, out, add, files, replace=frozenset(): staged.update(files=files, replace=replace))
    result = sfa_publish.cmd_stage_posters(cfg, base, overlay, tmp_path / "out")
    assert sorted(staged["files"]) == [f"announcement-binding-receipts/{PAGE}-zh-Hans.json", f"posters/{PAGE}/zh-Hans-abc.png", "weekly-announcements-v1.json"]
    assert staged["replace"] == {"weekly-announcements-v1.json", f"announcement-binding-receipts/{PAGE}-zh-Hans.json"}, "an image is never overwritten"
    assert result["announcements"] == {"zh-Hans": f"/posters/{PAGE}/zh-Hans-abc.png"}
    (overlay / "weekly-announcements-v1.json").write_text(json.dumps({"announcements": [{**other, "locale": "es"}, mine]}))
    with pytest.raises(ValueError, match="another page"):
        sfa_publish.cmd_stage_posters(cfg, base, overlay, tmp_path / "out2")
    (overlay / "weekly-announcements-v1.json").write_text(json.dumps({"announcements": [other, mine]}))
    (overlay / "multilingual-v5.json").write_text("{}")
    with pytest.raises(ValueError, match="Not a poster file"):
        sfa_publish.cmd_stage_posters(cfg, base, overlay, tmp_path / "out3")
