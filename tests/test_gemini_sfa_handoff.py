"""Manual SFA entry must reuse the same frozen Gemini package as the weekly driver."""
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "experiments" / "sentence-first-agent"))
import sfa  # noqa: E402
from test_weekly_gemini import approve, driver, native, start  # noqa: E402,F401


@pytest.fixture
def approved(driver, native, monkeypatch):
    record = approve(driver, start(driver), {"replace": {"u0001": "Hello Jack."}})
    assert record["state"] == "layer1_ready" and len(native) == 1
    ops = driver.work_root / "tools" / "ops"
    ops.parent.mkdir(exist_ok=True)
    ops.symlink_to(ROOT / "tools" / "ops", target_is_directory=True)
    monkeypatch.setattr(sfa, "ROOT", driver.work_root)
    return driver.source_run(record) / "layer1" / "english-source.json"


def args(*flags):
    return sfa.build_parser().parse_args(["start", "--run", "manual-zh", "--locale", "zh-Hans",
                                         "--units", "0:2", "--sync", "--no-publish", *map(str, flags)])


def test_english_and_timeline_flags_use_the_identical_approved_native_package(approved, native, tmp_path):
    sibling = approved.parent.parent / "layer1-whisperx" / "english-source.approved.json"
    sibling.parent.mkdir()
    sibling.write_text("{}")
    auto, manual = args("--timeline-package", approved), args("--english-package", approved)
    for a in (auto, manual):
        sfa.resolve_timeline_package(a)
        assert a.english_package == a.timeline_package == approved
        assert a.timeline_source == "explicit"
        assert a.anchor == approved.with_name("anchor-manifest.json")
        assert a.media == approved.parent.parent / "source" / "episode.mp4"
    assert vars(auto) == vars(manual)
    assert len(native) == 1

    for flags in (("--english-package", approved, "--allow-parent-timeline"),
                  ("--english-package", approved, "--timeline-package", sibling),
                  ("--timeline-package", approved, "--media", tmp_path / "other.mp4"),
                  ("--allow-parent-timeline", "--anchor", auto.anchor)):
        with pytest.raises(sfa.SetupError, match="Gemini"):
            sfa.resolve_timeline_package(args(*flags))


@pytest.mark.parametrize("change", ["package", "raw", "kickoff", "outcome", "detached", "replay"])
def test_manual_gemini_cannot_bypass_frozen_evidence(approved, driver, change):
    root = approved.parent
    production = driver.store.production_dir(root.parent.name.removesuffix("-source"))
    if change == "raw":
        (root / "gemini.raw.json").write_text("{}")
    elif change == "kickoff":
        (production / "kickoff.json").unlink()
    elif change == "outcome":
        next((production / "gates/l1.english-review/outcomes").glob("*.json")).unlink()
    elif change == "detached":
        (production / "production.json").unlink()
    elif change == "replay":
        manifest = root / "anchor-manifest.json"
        data = json.loads(manifest.read_bytes())
        data["input"]["gemini"]["replay"] = True
        manifest.write_text(json.dumps(data))
    else:
        data = json.loads(approved.read_bytes())
        data["units"][0]["english"] = "Different."
        approved.write_text(json.dumps(data))
    for flag in ("--english-package", "--timeline-package"):
        with pytest.raises(sfa.SetupError):
            sfa.resolve_timeline_package(args(flag, approved))


def test_manual_gemini_cannot_relabel_an_existing_clip(approved, tmp_path):
    a = args("--english-package", approved)
    sfa.resolve_timeline_package(a)
    run = tmp_path / "manual"
    run.mkdir()
    (run / "clip.json").write_text("{}")
    with pytest.raises(sfa.SetupError, match="without the original"):
        sfa._check_gemini_resume(a, run, {})
    inputs = {"timelinePackageSha256": a.timeline_package_sha, "timelinePackage": str(approved), "units": "0:2"}
    (run / "setup.json").write_text(json.dumps({"inputs": inputs}))
    sfa._check_gemini_resume(a, run, {})
    with pytest.raises(sfa.SetupError, match="original approved"):
        sfa._check_gemini_resume(args("--allow-parent-timeline"), run, {})
    inputs["timelinePackageSha256"] = "f" * 64
    (run / "setup.json").write_text(json.dumps({"inputs": inputs}))
    with pytest.raises(sfa.SetupError, match="differ"):
        sfa._check_gemini_resume(a, run, {})
