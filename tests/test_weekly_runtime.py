"""Offline CLI routing. The simulated installed scripts never load a production job."""
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/ops"))
from weekly_runtime import installed_cli  # noqa: E402


@pytest.mark.parametrize(("name", "args"), [
    ("weekly_auto", ["pending"]),
    ("weekly_auto", ["--no-push", "start", "--trigger", "relative file.json"]),
    ("weekly_auto", ["route", "--saturday", "2026-12-12"]),
    ("weekly_auto", ["rebuild-english", "--production", "test-sermon"]),
    ("weekly_auto", ["reconcile", "--production", "test-sermon", "--outcome", "not_charged"]),
    ("weekly_auto", ["apply", "--production", "test-sermon"]),
    ("review_gate_server", ["serve"]),
    ("review_cloud_sync", ["--config", "cloud.json", "watch"]),
])
@pytest.mark.parametrize("grant_key", ["weeklyGemini", "weeklyGeminiDefault"])
def test_production_entry_uses_installed_python_only(name, args, tmp_path, monkeypatch, grant_key):
    support = tmp_path / "support"
    installed = tmp_path / "installed"
    entry = installed / "tools/ops" / f"{name}.py"
    source = str(ROOT / "tools/ops" / entry.name)
    support.mkdir()
    grant = {"workRoot": str(installed), grant_key: {"enabled": True}}
    assert installed_cli(source, installed, args, support=support) is None
    (support / "local.json").write_text(json.dumps(grant))
    assert installed_cli(source, tmp_path / "other", args, support=support) is None
    with pytest.raises(SystemExit, match="检出"):
        installed_cli(source, None, args, support=support)
    entry.parent.mkdir(parents=True)
    (entry.parent / "weekly_runtime.py").touch()
    python = installed / ".venv/bin/python"
    python.parent.mkdir(parents=True)
    python.symlink_to(sys.executable)
    monkeypatch.setenv("PYTHONPATH", "other-checkout")
    entry.write_text("import sys,os\n"
                     f"assert sys.argv[1:] == {args!r}\n"
                     "assert 'PYTHONPATH' not in os.environ\n"
                     f"assert os.getcwd() == {str(Path.cwd())!r}\n"
                     "raise SystemExit(17)\n")
    assert installed_cli(source, None if name == "weekly_auto" else installed, args, support=support) == 17
    assert installed_cli(str(entry), installed, args, support=support) is None
