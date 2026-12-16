"""The sermon title is not needed to start a production: it can be filled in at any time before the
publish authorization (tools/ops/weekly_title.py, `weekly_auto.py title set`).

Layers 1 to 3 run without it, the page configuration waits for it instead of failing, a title filled
in by someone else is shown as not approved until a person approves it, and a title changed after the
page was prepared makes the driver prepare the page again. Nothing here touches a network.
"""
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ops"))
import weekly_auto  # noqa: E402
import weekly_auto_publish as wp  # noqa: E402
import weekly_title  # noqa: E402
from test_weekly_auto import REVIEWER, kickoff_payload, start, submit  # noqa: E402
from test_weekly_auto_publish import authorize, make, publish_calls, to_authorization  # noqa: E402,F401  (make is the fixture)
from test_weekly_auto_tracks import NAME, approve_track  # noqa: E402
from weekly_auto_helpers import missing_english  # noqa: E402

SUNDAY = "2026-11-22"
OTHER_TABLE = ("# 另一张表\n\n## 另一个系列（`another-series`）\n\n"
               "| 周次 | 日期 | 英文原标题 | 经文 | 讲员 | 中文 | 韩文 | 西班牙语 |\n|---|---|---|---|---|---|---|---|\n"
               "| 1 | 2026-01-04 | Something else | 约 1 | Eric Geiger | 别的 | 다른 것 | Otra cosa |\n")
LATE = {"english": "A late title", "scripture": "路 2:1–7", "seriesKey": "late-series", "week": 3,
        "series.zh-Hans": "后补系列", "series.ko": "나중 시리즈", "series.es": "Serie tardía",
        "title.zh-Hans": "后补的讲题", "title.ko": "나중에 채운 제목", "title.es": "Un título tardío"}
PAGE = "late-a-late-title-20261122"


def unknown_week(driver, tmp_path):
    """The title table does not have this Sunday, which is how most weeks start."""
    table = tmp_path / "titles.md"
    table.write_text(OTHER_TABLE, encoding="utf-8")
    driver.config["defaults"]["titleTable"] = str(table)
    return driver


def to_the_page(driver):
    """Kickoff without a title, the English table, and all three tracks approved."""
    start(driver)
    data = driver.store.descriptor(NAME, "l0.decisions", REVIEWER)["data"]
    assert data["title"]["basis"] == "missing" and data["title"]["titles"] == {}
    submit(driver, NAME, "l0.decisions", kickoff_payload(driver, NAME), key="a" * 20)
    submit(driver, NAME, "l1.english-review", {"edits": {}, "heardUnitIds": []}, key="b" * 20)
    driver.advance(NAME)
    for locale in ("zh-Hans", "ko", "es"):
        approve_track(driver, locale)
    return driver.advance(NAME)


def page_folder(tmp_path):
    return tmp_path / "artifacts" / "sentence-first-agent" / f"{NAME}-publish"


# ---------------------------------------------------------------- the whole way

def test_a_week_without_a_title_runs_to_the_tracks_and_the_page_waits_for_the_title(make, tmp_path):
    driver = unknown_week(make(), tmp_path)
    record = to_the_page(driver)
    stages = record["stages"]
    assert all(stages[name]["state"] == "done" for name in stages if name.startswith(("l1.", "l2.", "l3.", "gate.track.")))
    assert stages["l4.config"]["state"] == "waiting"
    assert record["state"] == "running" and not any(s["state"] == "failed" for s in stages.values()), "a missing title is not a failure"
    assert record["worker"]["stage"] == "等讲题" and "英文讲题" in record["worker"]["detail"] and record["worker"]["stageEn"] == "Waiting for the sermon title"
    titles = driver.notifier().titles()
    assert f"[同行] 讲题待补 · {SUNDAY}" in titles and titles[-1] == f"[同行] 只差讲题 · {SUNDAY}"
    assert "中文讲题" in driver.notifier().messages[-1].body and "不用重跑" in driver.notifier().messages[-1].body
    driver.advance(NAME)
    assert driver.notifier().titles() == titles, "the same thing missing is said once"
    assert driver.run_command.order == [], "nothing of the page was prepared without a title"

    report = driver.set_title(SUNDAY, LATE, by="title-scout", source="https://example.invalid/series")
    mine = report["productions"][0]
    assert mine["production"] == NAME and mine["missing"] == [] and mine["titles"]["ko"] == "나중에 채운 제목"
    assert set(mine["unapproved"]) == set(weekly_title.PAGE_FIELDS), "a value written after the kickoff that no person approved"
    record = driver.advance(NAME)
    assert record["stages"]["gate.publish"]["state"] == "done" and record["stages"]["wait.publish"]["state"] == "waiting"
    assert record["episode"]["title"] == "后补的讲题" and record["page"]["pageId"] == PAGE

    folder = page_folder(tmp_path)
    page = json.loads((folder / "page-config.json").read_text())
    assert page["pageId"] == PAGE and page["title"] == "后补的讲题"
    assert page["meta"]["es"] == {**page["meta"]["es"], "title": "Un título tardío", "series": "Serie tardía", "scripture": "Lucas 2:1-7"}
    check = page["titleCheck"]
    assert check["table"] == f"artifacts/sentence-first-agent/{NAME}-publish/title-table.md" and check["seriesKey"] == "late-series"
    assert check["mode"] == "approved_exception" and "本期标题记录" in check["reason"]
    # the publish driver's own title check reads the week's table and agrees with the page
    import sfa_publish
    result = sfa_publish.cmd_check_title(sfa_publish.load_config(folder / "page-config.json", root=tmp_path))
    assert result["ok"] and result["week"] == 3 and result["tableRow"]["ko"] == "나중에 채운 제목", result["problems"]

    intent = json.loads((folder / "publish-intent.json").read_text())
    assert intent["title"]["fromTable"] is False and intent["title"]["record"]["filledBy"] == ["title-scout"]
    gate = driver.store.descriptor(NAME, "l4.publish.authorization", REVIEWER)
    assert missing_english(gate) == [], "the authorization page reads in English too"
    data = gate["data"]
    assert [item["key"] for item in data["preconditions"]][-1] == "titles" and data["preconditions"][-1]["ok"] is None
    assert "title-scout" in data["page"]["titleCheck"]["detail"] and "还没有人批准" in data["page"]["titleCheck"]["detail"]
    assert "nobody has approved" in data["page"]["titleCheck"]["detailEn"]
    assert [row["title"] for row in data["page"]["locales"]] == ["后补的讲题", "나중에 채운 제목", "Un título tardío"]

    authorize(driver)
    record = driver.advance(NAME)
    # The first deployment goes out under this authorization. The stand-in for the publish driver writes the
    # second snapshot's content only for its own fixed page, so the stages after it are covered by the
    # tests below, whose page is that one.
    assert publish_calls(driver) == ["publish"] and record["stages"]["l4.deploy1"]["state"] == "done"
    granted = json.loads((tmp_path / "artifacts" / "weekly-auto" / NAME / "publish-authorization.json").read_text())
    assert set(granted["titlesApprovedHere"]) == set(weekly_title.PAGE_FIELDS) and granted["authorizedBy"]["name"] == REVIEWER["name"]


def test_a_poster_concept_is_not_drafted_ahead_without_a_title_and_that_holds_nothing(make, tmp_path):
    """The poster's head start reads the titles the page will carry. A week whose title is not in yet has
    none: the head start is set aside without a notice, as when it cannot be drafted, and the tracks go on."""
    driver = unknown_week(make(poster=True), tmp_path)
    record = to_the_page(driver)
    early = record["poster"]["early"]
    assert early["state"] == "failed" and "页面还缺" in early["message"] and "title set" in early["message"]
    assert record["stages"]["l4.config"]["state"] == "waiting" and record["state"] == "running"
    assert not any(name.startswith("poster:") for name in driver.run_command.order)
    assert not any("海报" in title for title in driver.notifier().titles())


def test_a_title_a_person_approved_needs_no_second_look_on_the_authorization_page(make, tmp_path):
    driver = unknown_week(make(), tmp_path)
    to_the_page(driver)
    driver.set_title(SUNDAY, LATE, by="title-scout", approved_by="Me")
    driver.advance(NAME)
    data = driver.store.descriptor(NAME, "l4.publish.authorization", REVIEWER)["data"]
    assert "titles" not in [item["key"] for item in data["preconditions"]]
    assert "Me 已批准" in data["page"]["titleCheck"]["detail"] and "标题表" in data["page"]["titleCheck"]["detail"]
    authorize(driver)
    driver.advance(NAME)
    granted = json.loads((tmp_path / "artifacts" / "weekly-auto" / NAME / "publish-authorization.json").read_text())
    assert granted["titlesApprovedHere"] == []


def test_a_title_filled_in_before_the_source_arrives_is_what_the_kickoff_page_offers(make, tmp_path):
    driver = unknown_week(make(), tmp_path)
    weekly_title.fill(driver.store.root, SUNDAY, {**LATE, "speaker": "Eric Geiger"}, by="title-scout", now="2026-11-19T18:00:00+00:00")
    preview = driver.title_report(SUNDAY)
    assert preview["productions"] == [] and preview["preview"]["missing"] == [] and preview["approved"] is False
    start(driver)
    data = driver.store.descriptor(NAME, "l0.decisions", REVIEWER)["data"]
    assert data["title"]["basis"] == "title_slot" and data["title"]["english"] == "A late title" and data["title"]["week"] == 3
    assert data["title"]["titles"] == {"zh-Hans": "后补的讲题", "ko": "나중에 채운 제목", "es": "Un título tardío"}
    assert data["passages"]["basis"] == "title_table" and data["passages"]["value"], "the record's passage starts the scripture marks"
    payload = kickoff_payload(driver, NAME)
    payload["title"]["titles"] = {**payload["title"]["titles"], "zh-Hans": "审核人改过的讲题"}       # the reviewer's own wording stands
    submit(driver, NAME, "l0.decisions", payload, key="a" * 20)
    submit(driver, NAME, "l1.english-review", {"edits": {}, "heardUnitIds": []}, key="b" * 20)
    driver.advance(NAME)
    assert not any("讲题待补" in title for title in driver.notifier().titles())
    episode = json.loads((tmp_path / "artifacts" / "weekly-auto" / NAME / "episode.json").read_text())
    assert episode["englishTitle"] == "A late title" and episode["titles"]["zh-Hans"] == "审核人改过的讲题" and episode["series"]["ko"] == "나중 시리즈"
    for locale in ("zh-Hans", "ko", "es"):
        approve_track(driver, locale)
    driver.advance(NAME)
    page = json.loads((page_folder(tmp_path) / "page-config.json").read_text())
    assert page["title"] == "审核人改过的讲题" and page["meta"]["ko"]["title"] == "나중에 채운 제목"
    intent = json.loads((page_folder(tmp_path) / "publish-intent.json").read_text())
    assert intent["title"]["unapproved"] == [], "everything was on the kickoff page the reviewer approved"
    assert intent["title"]["basis"]["title.zh-Hans"] == "kickoff_page" and intent["title"]["basis"]["scripture"] == "title_slot"


def test_a_week_in_the_title_table_is_configured_exactly_as_before(make, tmp_path):
    driver = make()
    to_authorization(driver)
    page = json.loads((page_folder(tmp_path) / "page-config.json").read_text())
    assert "table" not in page["titleCheck"] and "标题表第 11 周" in page["titleCheck"]["reason"]
    assert not (page_folder(tmp_path) / "title-table.md").exists()
    intent = json.loads((page_folder(tmp_path) / "publish-intent.json").read_text())
    assert intent["title"]["fromTable"] is True and intent["title"]["unapproved"] == [] and intent["title"]["record"] is None


# ---------------------------------------------------------------- a title that changes

def test_a_title_changed_before_the_authorization_prepares_the_page_again_and_asks_again(make, tmp_path):
    driver = make()
    to_authorization(driver)
    first = driver.store.descriptor(NAME, "l4.publish.authorization", REVIEWER)
    authorize(driver)                                       # sent for the page as it was
    driver.set_title(SUNDAY, {"title.zh-Hans": "耶稣必要再来"}, by="Me", approved_by="Me")
    before = list(driver.run_command.order)
    record = driver.advance(NAME)
    assert publish_calls(driver) == [], "the authorization for the old title deployed nothing"
    assert record["stages"]["wait.publish"]["state"] == "waiting"
    assert driver.run_command.order[len(before):][:3] == ["validate", "preflight", "assets"], "the page was prepared again"
    again = driver.store.descriptor(NAME, "l4.publish.authorization", REVIEWER)
    assert again["revision"] == first["revision"] + 1 and again["state"] == "open"
    assert again["data"]["page"]["locales"][0]["title"] == "耶稣必要再来"
    titles = driver.notifier().titles()
    assert f"[同行] 标题改了，页面重新准备 · {SUNDAY}" in titles and "[同行] 决定没有生效 · 发布" in titles
    page = json.loads((page_folder(tmp_path) / "page-config.json").read_text())
    assert page["title"] == "耶稣必要再来" and page["titleCheck"]["table"].endswith("title-table.md")
    authorize(driver, key="q" * 20)
    driver.advance(NAME)
    assert len(publish_calls(driver)) == 2


def test_after_the_authorization_the_title_cannot_be_changed_here(make, tmp_path):
    driver = make()
    to_authorization(driver)
    authorize(driver)
    driver.advance(NAME)
    with pytest.raises(weekly_title.TitleError, match="已经授权"):
        driver.set_title(SUNDAY, {"title.zh-Hans": "另一个讲题"}, by="someone")
    assert weekly_title.read_slot(driver.store.root, SUNDAY) is None
    # written straight into the record, past the command: the driver says so once and changes nothing
    weekly_title.fill(driver.store.root, SUNDAY, {"title.zh-Hans": "另一个讲题"}, by="someone")
    calls = list(driver.run_command.order)
    driver.advance(NAME)
    driver.advance(NAME)
    assert driver.run_command.order == calls
    assert driver.notifier().titles().count(f"[同行] 标题改动没有采用 · {wp.page_id('revelation', 'Jesus will return', SUNDAY)}") == 1
    assert json.loads((page_folder(tmp_path) / "page-config.json").read_text())["title"] == "耶稣必再来"


# ---------------------------------------------------------------- the record itself

def test_the_record_keeps_who_wrote_each_value_and_an_approval_covers_only_what_it_saw(tmp_path):
    slot = weekly_title.fill(tmp_path, SUNDAY, {"english": "  A   late title ", "title.zh-Hans": "后补的讲题"}, by="scout", now="2026-11-21T01:00:00+00:00")
    assert slot["values"] == {"english": "A late title", "title.zh-Hans": "后补的讲题"} and not weekly_title.approved(slot)
    slot = weekly_title.fill(tmp_path, SUNDAY, {"title.ko": "제목"}, by="Me", approved_by="Me", now="2026-11-21T02:00:00+00:00")
    assert weekly_title.approved(slot) and slot["approval"]["by"] == "Me"
    assert slot["filled"]["english"] == {"at": "2026-11-21T01:00:00+00:00", "by": "scout"} and slot["filled"]["title.ko"]["by"] == "Me"
    same = weekly_title.fill(tmp_path, SUNDAY, {"english": "A late title", "speaker": "Eric Geiger"}, by="scout", now="2026-11-21T03:00:00+00:00")
    assert weekly_title.approved(same), "the speaker is not on the page, and an unchanged value is not a new one"
    assert same["filled"]["english"]["at"] == "2026-11-21T01:00:00+00:00"
    changed = weekly_title.fill(tmp_path, SUNDAY, {"title.ko": "다른 제목"}, by="scout", now="2026-11-21T04:00:00+00:00")
    assert not weekly_title.approved(changed), "a title changed after the approval is not approved"
    cleared = weekly_title.fill(tmp_path, SUNDAY, {"title.ko": None}, by="scout", now="2026-11-21T05:00:00+00:00")
    assert "title.ko" not in cleared["values"] and "title.ko" not in cleared["filled"] and len(cleared["history"]) == 5
    assert weekly_title.read_slot(tmp_path, SUNDAY) == cleared and weekly_title.read_slot(tmp_path, "2026-11-29") is None


@pytest.mark.parametrize("sunday, values, message", [
    ("2026-13-40", {"english": "x"}, "不是一个日期"), ("next sunday", {"english": "x"}, "YYYY-MM-DD"),
    (SUNDAY, {"title.zh-Hans": "一 | 二"}, "竖线"), (SUNDAY, {"seriesKey": "Not A Key"}, "系列键"),
    (SUNDAY, {"week": 0}, "周次"), (SUNDAY, {"title.fr": "titre"}, "不认识的标题字段"), (SUNDAY, {"english": "x" * 201}, "200")])
def test_a_value_that_cannot_be_kept_is_refused_and_nothing_is_written(tmp_path, sunday, values, message):
    with pytest.raises(weekly_title.TitleError, match=message):
        weekly_title.fill(tmp_path, sunday, values, by="scout")
    assert not (tmp_path / "titles").exists()


def test_the_kickoff_pages_value_stands_unless_the_record_was_written_after_the_decision():
    table = (ROOT / "docs" / "series-sermon-titles.zh.md").read_text(encoding="utf-8")
    kickoff = {"decidedAt": "2026-11-22T04:00:00+00:00", "title": {"english": "Jesus will return", "format": "title_only",
                                                                  "titles": {"zh-Hans": "开工页的讲题", "ko": "", "es": "Jesús volverá"}}}
    slot = {"values": {"title.zh-Hans": "更早的提议", "title.ko": "기록의 제목", "title.es": "Jesús regresará"},
            "filled": {"title.zh-Hans": {"at": "2026-11-21T00:00:00+00:00", "by": "scout"}, "title.ko": {"at": "2026-11-21T00:00:00+00:00", "by": "scout"},
                       "title.es": {"at": "2026-11-22T05:00:00+00:00", "by": "scout"}}}
    names = lambda zh: {"zh-Hans": zh, "ko": "요한계시록", "es": "Apocalipsis"}
    title = weekly_title.resolve(sunday=SUNDAY, locales=["zh-Hans", "ko", "es"], slot=slot, kickoff=kickoff, table_text=table,
                                 series_names=names, scripture_names=wp.scripture_names)
    assert title["titles"] == {"zh-Hans": "开工页的讲题", "ko": "기록의 제목", "es": "Jesús regresará"}
    assert [title["basis"][f"title.{locale}"] for locale in ("zh-Hans", "ko", "es")] == ["kickoff_page", "title_slot", "title_slot"]
    assert title["scripture"] == "启 19:11–21:8" and title["basis"]["scripture"] == "title_table" and title["seriesKey"] == "revelation-comfort-and-hope"
    assert title["missing"] == [] and not title["fromTable"] and title["unapproved"] == ["title.ko", "title.es"]
    # nothing but the table: the page says what the table says and needs no approval of its own
    plain = weekly_title.resolve(sunday=SUNDAY, locales=["zh-Hans", "ko", "es"], slot=None, kickoff=None, table_text=table, series_names=names)
    assert plain["fromTable"] and plain["titles"]["zh-Hans"] == "耶稣必再来" and plain["unapproved"] == [] and plain["slot"] is None
    # a passage no book is recognized in is something still to supply, with the reason
    odd = weekly_title.resolve(sunday="2031-01-05", locales=["zh-Hans"], slot={"values": {"english": "X", "scripture": "某书 1:1"}, "filled": {}},
                               kickoff=None, table_text=table, scripture_names=wp.scripture_names)
    assert "scripture" in odd["missing"] and "title.zh-Hans" in odd["missing"] and "认不出书卷" in odd["problems"][0]


# ---------------------------------------------------------------- the command

def test_the_command_fills_and_shows_the_record_and_says_what_is_still_missing(make, tmp_path, capsys):
    driver = unknown_week(make(), tmp_path)
    base = ["--work-root", str(tmp_path), "--config", str(driver.config_path), "--no-push", "title"]
    assert weekly_auto.main([*base, "set", "--sunday", SUNDAY, "--english", "A late title", "--scripture", "路 2:1–7", "--zh", "后补的讲题",
                             "--series-key", "late-series", "--series-zh", "后补系列", "--by", "title-scout", "--source", "https://example.invalid/s"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["path"] == f"artifacts/weekly-auto/titles/{SUNDAY}.json" and report["record"]["values"]["title.zh-Hans"] == "后补的讲题"
    assert report["preview"]["missing"] == ["title.ko", "title.es", "series.ko", "series.es"] and report["approved"] is False
    assert weekly_auto.main([*base, "set", "--sunday", SUNDAY, "--clear", "title.zh-Hans", "--by", "title-scout"]) == 0
    assert "title.zh-Hans" in json.loads(capsys.readouterr().out)["preview"]["missing"]
    assert weekly_auto.main([*base, "show", "--sunday", SUNDAY]) == 0
    assert json.loads(capsys.readouterr().out)["record"]["updatedBy"] == "title-scout"
    for arguments, message in ((["set", "--sunday", SUNDAY, "--scripture", "某书 1:1", "--by", "x"], "认不出书卷"),
                               (["set", "--sunday", SUNDAY, "--ko", "제목"], "--by"), (["set", "--sunday", SUNDAY, "--by", "x"], "没有要填的内容")):
        with pytest.raises(SystemExit, match=message):
            weekly_auto.main([*base, *arguments])
