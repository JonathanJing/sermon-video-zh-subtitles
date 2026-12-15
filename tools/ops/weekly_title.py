#!/usr/bin/env python3
"""One week's sermon title, in a place that can be filled at any time before the page is prepared.

The title table (docs/series-sermon-titles.zh.md) lives in Git, and the production Mac runs a pinned
checkout, so a title that was not registered before Saturday used to mean a commit on the production
branch. Translation and dubbing never needed the title; only the page does. This module keeps one
file per Sunday under the work root,

    artifacts/weekly-auto/titles/<YYYY-MM-DD>.json

that a person or an agent fills with `weekly_auto.py title set`, before the source arrives or while
Layers 1 to 3 run. The driver reads it wherever it read the title table, and the page configuration
waits for it instead of failing.

What is written here is a proposal until a person has approved it: a fill records who wrote each value
and when, and an approval is a separate fact that covers the values as they were at that moment. A
later change is unapproved again. The publish authorization page shows the titles and says which of
them nobody has approved yet.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from pathlib import Path

SCHEMA = "weekly-auto-title-v1"
LOCALES = ("zh-Hans", "ko", "es")
FOLDER = "titles"
# Every value a page needs, by the name it is filled under.
FIELDS = ("english", "scripture", "speaker", "week", "seriesKey",
          *(f"series.{locale}" for locale in LOCALES), *(f"title.{locale}" for locale in LOCALES))
# The values a page shows: an approval covers these.
PAGE_FIELDS = tuple(name for name in FIELDS if name not in ("speaker", "week"))
FIELD_NAMES = {"english": "英文讲题", "scripture": "经文", "speaker": "讲员", "week": "周次", "seriesKey": "系列键",
               "series.zh-Hans": "中文系列名", "series.ko": "韩语系列名", "series.es": "西班牙语系列名",
               "title.zh-Hans": "中文讲题", "title.ko": "韩语讲题", "title.es": "西班牙语讲题"}
FIELD_NAMES_EN = {"english": "English title", "scripture": "scripture", "speaker": "speaker", "week": "week", "seriesKey": "series key",
                  "series.zh-Hans": "Chinese series name", "series.ko": "Korean series name", "series.es": "Spanish series name",
                  "title.zh-Hans": "Chinese title", "title.ko": "Korean title", "title.es": "Spanish title"}
_SUNDAY = re.compile(r"\d{4}-\d{2}-\d{2}")
_SERIES_KEY = re.compile(r"[a-z0-9][a-z0-9-]*")
_HEADING = re.compile(r"##\s+(.+?)（`([a-z0-9][a-z0-9-]*)`）\s*$")


class TitleError(ValueError):
    """A value that cannot be kept; the message says which and why."""


def slot_path(store_root: Path, sunday: str) -> Path:
    if not isinstance(sunday, str) or not _SUNDAY.fullmatch(sunday):
        raise TitleError(f"主日日期要写成 YYYY-MM-DD，得到 {sunday!r}")
    try:
        dt.date.fromisoformat(sunday)
    except ValueError as exc:
        raise TitleError(f"主日日期 {sunday!r} 不是一个日期") from exc
    return Path(store_root) / FOLDER / f"{sunday}.json"


def read_slot(store_root: Path, sunday: str) -> dict | None:
    path = slot_path(store_root, sunday)
    if not path.is_file():
        return None
    slot = json.loads(path.read_text(encoding="utf-8"))
    if slot.get("schemaVersion") != SCHEMA or slot.get("sunday") != sunday:
        raise TitleError(f"{path.name} 不是这一周的标题记录")
    return slot


def page_sha(values: dict) -> str:
    """What an approval is about: the values a page shows, and nothing else."""
    shown = {name: values[name] for name in PAGE_FIELDS if values.get(name) not in (None, "")}
    return hashlib.sha256(json.dumps(shown, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def approved(slot: dict | None) -> bool:
    """A person approved the values as they are now."""
    approval = (slot or {}).get("approval")
    return bool(approval and approval.get("pageSha256") == page_sha(slot["values"]))


def _clean(name: str, value):
    if name not in FIELDS:
        raise TitleError(f"不认识的标题字段 {name!r}；可以填：{'、'.join(FIELDS)}")
    if value is None:
        return None
    if name == "week":
        if isinstance(value, bool) or not str(value).strip().isdigit() or int(value) < 1:
            raise TitleError(f"周次要是正整数，得到 {value!r}")
        return int(value)
    text = re.sub(r"\s+", " ", str(value)).strip()
    if "|" in text:
        raise TitleError(f"{FIELD_NAMES[name]}里不能有竖线「|」")
    if len(text) > 200:
        raise TitleError(f"{FIELD_NAMES[name]}超过 200 个字符")
    if name == "seriesKey" and text and not _SERIES_KEY.fullmatch(text):
        raise TitleError(f"系列键只用小写字母、数字和连字符，得到 {text!r}")
    return text or None


def fill(store_root: Path, sunday: str, values: dict, *, by: str, source: str | None = None, approved_by: str | None = None,
         note: str | None = None, now: str | None = None) -> dict:
    """Write some values (None or "" removes one) and, optionally, a person's approval of the result.

    Only a value that actually changes gets a new "filled" entry, so a later resolver can tell what was
    written after a kickoff decision from what that decision already saw."""
    by = re.sub(r"\s+", " ", str(by or "")).strip()
    if not by:
        raise TitleError("要写明是谁填的（--by）")
    path = slot_path(store_root, sunday)
    now = now or dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    slot = read_slot(store_root, sunday) or {"schemaVersion": SCHEMA, "sunday": sunday, "values": {}, "filled": {}, "approval": None, "history": []}
    changed = {}
    for name, raw in values.items():
        value = _clean(name, raw)
        if slot["values"].get(name) == value:
            continue
        changed[name] = value
        if value is None:
            slot["values"].pop(name, None)
            slot["filled"].pop(name, None)
        else:
            slot["values"][name] = value
            slot["filled"][name] = {"at": now, "by": by}
    if approved_by is not None:
        approver = re.sub(r"\s+", " ", str(approved_by)).strip()
        if not approver:
            raise TitleError("批准人不能为空")
        slot["approval"] = {"by": approver, "at": now, "recordedBy": by, "pageSha256": page_sha(slot["values"])}
    if not changed and approved_by is None and not source and not note:
        return slot
    slot["history"].append({"at": now, "by": by, "changed": changed, **({"source": source} if source else {}),
                            **({"note": note} if note else {}), **({"approvedBy": slot["approval"]["by"]} if approved_by is not None else {})})
    slot["updatedAt"], slot["updatedBy"] = now, by
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{hashlib.sha256((now + by).encode()).hexdigest()[:8]}.tmp")
    temporary.write_text(json.dumps(slot, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    temporary.replace(path)
    return slot


# ---------------------------------------------------------------- the title table

def table_rows(table_text: str) -> list[dict]:
    """Every sermon row of the title table, with the series its section names."""
    rows, current = [], None
    for line in table_text.splitlines():
        heading = _HEADING.match(line.strip())
        if heading:
            current = {"zhName": heading.group(1).strip(), "key": heading.group(2)}
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if current and line.strip().startswith("|") and len(cells) == 8 and cells[0].isdigit():
            rows.append({"week": int(cells[0]), "date": cells[1], "english": cells[2], "scripture": cells[3], "speaker": cells[4],
                         "titles": dict(zip(LOCALES, cells[5:8])), "seriesKey": current["key"], "seriesZh": current["zhName"]})
    return rows


def table_row(table_text: str, *, english: str | None = None, sunday: str | None = None) -> dict | None:
    """The row for this English title; without one, the row dated this Sunday."""
    rows = table_rows(table_text)
    if english:
        return next((row for row in rows if row["english"].lower() == english.lower()), None)
    return next((row for row in rows if sunday and row["date"].startswith(sunday)), None)


# ---------------------------------------------------------------- what the page will carry

def _later(stamp: str | None, than: str | None) -> bool:
    """Written at or after `than`. The same second counts as after: a value is taken as seen by a
    decision only when it was certainly there before it."""
    if not stamp or not than:
        return bool(stamp)
    return dt.datetime.fromisoformat(stamp) >= dt.datetime.fromisoformat(than)


def resolve(*, sunday: str, locales: list[str], slot: dict | None, kickoff: dict | None, table_text: str,
            series_names=lambda zh_name: {}, scripture_names=None) -> dict:
    """The title of this week from its three sources, and what is still missing for a page.

    A value from the kickoff page stands unless the title record was written after that decision; the
    title table fills what neither has. `missing` lists field names (FIELDS). `unapproved` lists the
    page values that come from the title record without a person having seen them: written after the
    kickoff decision (or put in place of a title the kickoff left empty), and not approved since."""
    values, filled = (slot or {}).get("values") or {}, (slot or {}).get("filled") or {}
    title = (kickoff or {}).get("title") or {}
    decided = (kickoff or {}).get("decidedAt")
    basis, late, final, tabled = {}, [], {}, {}

    def pick(name: str, kicked, from_table):
        written, at = values.get(name), (filled.get(name) or {}).get("at")
        tabled[name] = from_table
        if written not in (None, "") and (kicked in (None, "") or _later(at, decided)):
            basis[name] = "title_slot"
            if kickoff is None or _later(at, decided) or name.startswith("title."):
                late.append(name)
            final[name] = written
        elif kicked not in (None, ""):
            basis[name], final[name] = "kickoff_page", kicked
        elif from_table not in (None, ""):
            basis[name], final[name] = "title_table", from_table
        else:
            final[name] = None
        return final[name]

    english = pick("english", title.get("english"), (table_row(table_text, sunday=sunday) or {}).get("english"))
    row = (table_row(table_text, english=english) if english else None) or {}
    titles = {locale: pick(f"title.{locale}", (title.get("titles") or {}).get(locale), (row.get("titles") or {}).get(locale)) for locale in locales}
    scripture = pick("scripture", None, row.get("scripture"))
    series_key = pick("seriesKey", None, row.get("seriesKey"))
    series_zh = values.get("series.zh-Hans") or row.get("seriesZh")
    known = dict(series_names(series_zh) or {}) if series_zh else {}
    series = {locale: pick(f"series.{locale}", None, known.get(locale) or (row.get("seriesZh") if locale == "zh-Hans" else None)) for locale in locales}
    missing, problems = [name for name, value in final.items() if not value], []
    if scripture and scripture_names is not None:
        try:
            scripture_names(scripture)
        except ValueError as exc:
            missing.append("scripture")
            problems.append(str(exc))
    # the page says exactly what the title table says: nothing here needs a second approval
    from_table = bool(row) and not missing and all(final[name] == tabled[name] for name in final)
    covered = from_table or approved(slot)
    return {"sunday": sunday, "english": english, "scripture": scripture, "week": values.get("week") or row.get("week"),
            "speaker": values.get("speaker") or row.get("speaker"),
            "seriesKey": series_key, "seriesZh": series.get("zh-Hans") or series_zh, "series": series, "titles": titles,
            "format": title.get("format") or "title_only", "basis": basis, "missing": missing, "problems": problems,
            "fromTable": from_table, "tableWeek": row.get("week"),
            "unapproved": [] if covered else [name for name in late if name in PAGE_FIELDS],
            "slot": ({"updatedAt": slot.get("updatedAt"), "updatedBy": slot.get("updatedBy"), "approval": slot.get("approval") if approved(slot) else None,
                      "filledBy": sorted({entry["by"] for name, entry in filled.items() if basis.get(name) == "title_slot"})}
                     if slot and "title_slot" in basis.values() else None)}


def resolved_sha(resolved: dict) -> str:
    """The identity of what a page was configured from: a different value here means a different page configuration."""
    shown = {name: resolved.get(name) for name in ("sunday", "english", "scripture", "seriesKey", "series", "titles", "format")}
    return hashlib.sha256(json.dumps(shown, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def one_row_table(resolved: dict) -> str:
    """This week's title as a title table of one row, which is the form the publish driver's title check reads."""
    titles = [resolved["titles"].get(locale) or "—" for locale in LOCALES]
    return (f"# 本期标题记录（{resolved['sunday']}）\n\n"
            "由 tools/ops/weekly_auto.py 从本期的标题记录、开工确认和标题表生成，供发布驱动核对页面标题；不要手改。\n\n"
            f"## {resolved['seriesZh']}（`{resolved['seriesKey']}`）\n\n"
            "| 周次 | 日期 | 英文原标题 | 经文 | 讲员 | 中文 | 韩文 | 西班牙语 |\n|---|---|---|---|---|---|---|---|\n"
            f"| {resolved.get('week') or 1} | {resolved['sunday']} | {resolved['english']} | {resolved['scripture']} | "
            f"{resolved.get('speaker') or '待核'} | {' | '.join(titles)} |\n")


def names(fields: list[str], english: bool = False) -> list[str]:
    table = FIELD_NAMES_EN if english else FIELD_NAMES
    return [table.get(name, name) for name in fields]
