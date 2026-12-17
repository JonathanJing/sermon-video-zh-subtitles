#!/usr/bin/env python3
"""Where a sentence-first run directory lives, in one place.

A run is always a directory under `artifacts/sentence-first-agent/`. Three spellings are
accepted, because all of them appear in the runbook and in the automation:

  name            `20261206-christmas-podcast-zh`            -> artifacts/sentence-first-agent/<name>
  repo path       `artifacts/sentence-first-agent/<name>`      -> resolved from the repository root
  absolute path   `/.../artifacts/sentence-first-agent/<n>`    -> used as given, must still be inside

Anything that resolves outside the artifact root is refused. `sfa.py start` and
`prepare_clip.py` share this rule: on 2026-12-08 `prepare_clip.py --run <bare name>`
wrote a whole run into the repository root because it took the argument as a plain path.
"""
from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ARTIFACT_ROOT = ROOT / "artifacts" / "sentence-first-agent"


class RunPathError(ValueError):
    """The value does not name a run directory under the artifact root."""


def artifact_root(repo: Path | None = None) -> Path:
    return (Path(repo) / "artifacts" / "sentence-first-agent") if repo else ARTIFACT_ROOT


def resolve_run(value: str, repo: Path | None = None) -> Path:
    """Resolve a run name or path to an absolute directory under the artifact root."""
    base = Path(repo or ROOT)
    root = artifact_root(base)
    path = Path(value)
    if path.is_absolute():
        resolved = path.resolve()
    elif path.parts and path.parts[0] == "artifacts":
        resolved = (base / path).resolve()
    else:
        resolved = (root / path).resolve()
    if root.resolve() not in resolved.parents:
        raise RunPathError(f"run directory must live under {root.relative_to(base)}/, got {resolved}")
    return resolved


def repo_relative(path: Path, repo: Path | None = None) -> str:
    try:
        return Path(path).resolve().relative_to(Path(repo or ROOT)).as_posix()
    except ValueError:
        return str(path)
