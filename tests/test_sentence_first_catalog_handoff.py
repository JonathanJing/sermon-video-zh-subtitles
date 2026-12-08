"""Catalog hand-off for the statistics API (B4).

The favourites/listening counts live in `sermon-feedback-api`, whose catalog.json must carry each
published track's current MP3 hash. That sync was missed on 2026-11-08, 2026-11-22 and 2026-12-06.
This hands the operator the entry list at build time instead of asking for hand-copied hashes.
"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "experiments" / "sentence-first-agent"))

import sfa_publish as P  # noqa: E402


def build_assets(root: Path, page_id: str, locales=("zh-Hans", "ko")):
    for locale in locales:
        for kind, suffix in (("media", "mp3"), ("content", "json"), ("captions", "json")):
            target = root / "public" / kind / page_id / f"{locale}.{suffix}"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(f"{kind}-{locale}".encode())
            if kind == "content":
                target.write_text(json.dumps({"title": f"title-{locale}", "date": "2026-12-06"}),
                                  encoding="utf-8")
    return root


def test_handoff_lists_every_locale_with_current_hashes(tmp_path):
    page_id = "example-page"
    assets = build_assets(tmp_path, page_id)
    cfg = SimpleNamespace(page_id=page_id, locales=["zh-Hans", "ko"], environment="production",
                          origin=lambda: "https://example.invalid")
    handoff = P.catalog_handoff(cfg, assets, {"zh-Hans": {"audioSeconds": 12.5}, "ko": {"audioSeconds": 13.0}})
    assert handoff["schemaVersion"] == "sentence-first-catalog-handoff-v1"
    assert [entry["targetLocale"] for entry in handoff["entries"]] == ["zh-Hans", "ko"]
    entry = handoff["entries"][0]
    assert entry["audioUrl"] == f"/media/{page_id}/zh-Hans.mp3"
    assert entry["audioSha256"] == P.sha_file(assets / "public" / "media" / page_id / "zh-Hans.mp3")
    assert entry["audioBytes"] > 0
    assert entry["durationSeconds"] == 12.5
    assert entry["title"] == "title-zh-Hans"
    assert "not a claim" in handoff["note"]
