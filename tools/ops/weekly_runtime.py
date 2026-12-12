"""Keep CLI invocations on the installed weekly checkout for a local Saturday grant."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys


def installed_cli(script: str, work_root: Path | None, argv: list[str] | None, *,
                  support: Path | None = None) -> int | None:
    """An explicit non-production root stays isolated. Never trust a path from a trigger."""
    base = support or Path.home() / "Library/Application Support/org.sermonvideo.weekly-auto"
    path = base / "local.json"
    if not path.is_file():
        return None
    local = json.loads(path.read_text(encoding="utf-8"))
    if not local.get("workRoot") or not (local.get("weeklyGemini") or local.get("weeklyGeminiDefault")):
        return None
    installed = Path(local["workRoot"]).resolve()
    if work_root is not None and Path(work_root).resolve() != installed:
        return None
    entry = installed / "tools" / "ops" / Path(script).name
    if Path(script).resolve() == entry:
        return None
    python = installed / ".venv/bin/python"
    if not python.is_file() or not entry.is_file() or not (entry.parent / "weekly_runtime.py").is_file():
        raise SystemExit("周更生产检出或解释器不完整。请检查部署，未在其他检出继续。")
    # Preserve the caller's cwd for relative trigger, config and fixes paths.
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    args = sys.argv[1:] if argv is None else argv
    return subprocess.run([str(python), str(entry), *args], env=env, check=False).returncode
