"""Badge wording must match the review receipt (B3).

2026-12-08 shipped a page whose Chinese badge said "已人工审核" while the Korean and Spanish ones
said "사용자 승인 배포 / Publicación autorizada", although the user had listened to all three tracks.
The badge is hand-written config text; nothing compared it with the receipt.
"""

import sys
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "experiments" / "sentence-first-agent"))

import sfa_publish as P  # noqa: E402


def cfg_with(badges: dict[str, str]):
    return SimpleNamespace(locales=list(badges), data={"meta": {locale: {"badge": badge}
                                                               for locale, badge in badges.items()}})


REVIEWED = {"zh-Hans": "证道播客 · AI 合成配音 · 已人工审核",
            "ko": "설교 팟캐스트 · AI 합성 음성 · 검토 완료",
            "es": "Pódcast del sermón · Voz sintetizada por IA · revisión de escucha"}
AUTHORIZED = {"zh-Hans": "证道播客 · AI 合成配音 · 提前授权",
              "ko": "설교 팟캐스트 · AI 합성 음성 · 승인 배포",
              "es": "Pódcast del sermón · Voz sintetizada por IA · publicación autorizada"}


def test_whole_track_with_reviewed_badges_passes():
    assert P._badge_checks(cfg_with(REVIEWED), {"reviewMode": "whole_track"}) == []


def test_whole_track_with_an_authorized_badge_is_a_problem():
    badges = dict(REVIEWED)
    badges["ko"] = AUTHORIZED["ko"]
    problems = P._badge_checks(cfg_with(badges), {"reviewMode": "whole_track"})
    assert [item["locale"] for item in problems] == ["ko"]
    assert "승인 배포" in problems[0]["detail"]


def test_advanced_authorization_requires_the_authorized_wording():
    verdict = {"reviewMode": "whole_track", "advancedAuthorizationLocales": ["es"]}
    problems = P._badge_checks(cfg_with(REVIEWED), verdict)
    assert [item["locale"] for item in problems] == ["es"]


def test_an_advanced_page_with_authorized_badges_passes():
    verdict = {"reviewMode": "whole_track", "advancedAuthorizationLocales": ["ko", "es"]}
    badges = {"zh-Hans": REVIEWED["zh-Hans"], "ko": AUTHORIZED["ko"], "es": AUTHORIZED["es"]}
    assert P._badge_checks(cfg_with(badges), verdict) == []


def test_a_missing_badge_is_reported():
    problems = P._badge_checks(cfg_with({"zh-Hans": ""}), {"reviewMode": "whole_track"})
    assert problems and "empty" in problems[0]["detail"]
