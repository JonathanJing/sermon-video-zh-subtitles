"""The page's download manifest, and where the reading-PDF stage sits in the publish order."""
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
for part in ("tools/ops", "packages/production/src"):
    sys.path.insert(0, str(ROOT / part))
import weekly_auto_publish as publish  # noqa: E402

SCHEMA = json.loads((ROOT / "schemas" / "sermon-page-downloads-v1.schema.json").read_text(encoding="utf-8"))


def manifest(**changes):
    value = publish.downloads_manifest("revelation-test-20261129", url="/pdf/revelation-test-20261129/reading.pdf",
                                       sha256="a" * 64, size=475600, page_count=32, content_sha256="b" * 64,
                                       english_sha256="c" * 64, at="2026-11-29T10:00:00+00:00")
    value.update(changes)
    return value


def test_manifest_matches_the_schema():
    jsonschema = pytest.importorskip("jsonschema")
    jsonschema.validate(manifest(), SCHEMA)


def test_the_manifest_cannot_grow_fields_that_the_page_does_not_read():
    jsonschema = pytest.importorskip("jsonschema")
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(manifest(poster={"url": "/posters/x.png"}), SCHEMA)


def test_the_reading_pdf_stage_runs_between_the_second_snapshot_and_its_deployment():
    stages = publish.PUBLISH_STAGES
    assert stages.index("l4.stage2") < stages.index("l4.reading_pdf") < stages.index("l4.deploy2")
