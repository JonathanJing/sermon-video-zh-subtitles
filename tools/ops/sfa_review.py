#!/usr/bin/env python3
"""Review pages for a sentence-first podcast production, on the same contract as weekly_auto.

    sfa_review.py register --production NAME --run RUN [-zh] [--page-config FILE]
                           [--segments FILE] [--speaker-map FILE]
                           [--sunday DATE] [--title TITLE] [--speaker SPEAKERS] [--page-id ID] [--rehearsal]
    sfa_review.py open speakers --production NAME [--min-share 0.8] [--notify]
    sfa_review.py apply [--production NAME] [--dry-run]
    sfa_review.py status [--production NAME]

A podcast production is a production like any other in artifacts/weekly-auto/<production>/:
the same review store, the same apps/review-web pages, the same decision contract and the same
receipt vocabulary. review_gate_server.py accepts the decision and review_cloud_sync.py mirrors
the production to the hosted review site; this driver connects the one step only the podcast has:

  l1.speakers   which diarization label is which speaker, and who said the sentences the word
                vote could not assign (share < minShare). The decision is checked against the
                files again here. On approval every locale run that shares the sentence table gets
                the confirmed speakerId per sentence, and receipts/<gate>-<decision>.json records
                the mapping, the reviewer, the decision and the four hashes it was bound to.

It never translates, dubs, publishes or sets content approval. A rehearsal writes the same files
with humanApproval=false. The speaker mapping in the review page replaces only the chat path
for this step; docs/podcast-dual-speaker-production.zh.md still owns the rest of Layer 1.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import shutil
import subprocess
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "development"))
import notify  # noqa: E402
import production_notices as notices  # noqa: E402
import review_gates  # noqa: E402
from review_gates import T, GateError  # noqa: E402
import run_journal  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
EXP = ROOT / "experiments" / "sentence-first-agent"
sys.path.append(str(EXP))
import assign_speakers  # noqa: E402  (the same word vote that produced the speakerId in the run)

SUPPORT = Path.home() / "Library" / "Application Support" / "org.sermonvideo.weekly-auto"
LOCALE_SUFFIX = {"zh-Hans": "zh", "ko": "ko", "es": "es"}
SPEAKER_GATE = "l1.speakers"
ENGLISH_GATE = "l1.english-review"
TRACK_GATE = "l3.review.{}"
PUBLISH_GATE = "l4.publish.authorization"
RECEIPT_SCHEMA = "sentence-first-speaker-mapping-v1"
LABELS_SCHEMA = "sentence-first-speaker-labels-v1"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read_json(path: Path, default=None):
    path = Path(path)
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path = Path(path)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    os.replace(temporary, path)


def production_dir(work_root: Path, production: str) -> Path:
    return review_gates.Store(work_root).production_dir(production)


def paths(work_root: Path, production: str) -> dict:
    folder = production_dir(work_root, production)
    return {"folder": folder, "media": folder / "media" / SPEAKER_GATE, "evidence": folder / "evidence" / SPEAKER_GATE,
            "receipts": folder / "receipts", "labels": folder / "evidence" / SPEAKER_GATE / "sentence-labels.json"}


def registry_names() -> dict:
    registry = read_json(ROOT / "config" / "speaker-voice-registry.json", {}) or {}
    return {item["speakerId"]: item.get("displayName") or item["speakerId"]
            for item in registry.get("speakers") or [] if item.get("speakerId")}


def episode_from_page_config(path: Path) -> dict:
    config = read_json(path)
    if not isinstance(config, dict):
        raise SystemExit(f"{path}: not a page config")
    source = config.get("source") or {}
    return {"pageId": config.get("pageId"), "sunday": source.get("date"), "title": config.get("title"),
            "speaker": config.get("speakers"), "locales": config.get("locales")}


def derive_production(run: Path) -> str:
    name = run.resolve().name
    for suffix in LOCALE_SUFFIX.values():
        if name.endswith(f"-{suffix}"):
            return name[: -len(suffix) - 1]
    return name


def resolve_paths(run: Path) -> dict:
    setup = read_json(run / "setup.json", {}) or {}
    inputs = setup.get("inputs") or {}
    segments, speaker_map = inputs.get("segments"), inputs.get("speakerMap")
    if not segments or not speaker_map:
        raise SystemExit(f"{run}/setup.json has no inputs.segments / inputs.speakerMap; pass --segments and --speaker-map")
    return {"segments": Path(segments).resolve(), "speakerMap": Path(speaker_map).resolve()}


# ---- the machine's per-sentence diarization label, recovered with the algorithm that assigned it
def compute_labels(rows: list[dict], segments: list[dict], media_start: float) -> dict[str, str]:
    votes = assign_speakers.text_votes(rows, segments)
    labels = {}
    for row, vote in zip(rows, votes):
        if sum(vote.values()):
            label = str(vote.most_common(1)[0][0])
        else:
            a, b = media_start + float(row["start"]), media_start + float(row["end"])
            overlap = collections.Counter()
            for segment in segments:
                seconds = min(b, segment["end_time"]) - max(a, segment["start_time"])
                if seconds > 0:
                    overlap[str(segment["speaker_id"])] += seconds
            if sum(overlap.values()):
                label = overlap.most_common(1)[0][0]
            else:
                nearest = min(segments, key=lambda s: min(abs(s["start_time"] - b), abs(s["end_time"] - a)))
                label = str(nearest["speaker_id"])
        labels[str(row["id"])] = label
    return labels


def speaker_table(mapping: dict, names: dict) -> dict[str, dict]:
    table = {}
    for label, entry in mapping.items():
        speaker_id = entry.get("speakerId") or assign_speakers.slug(entry.get("displayName") or str(label))
        table[str(label)] = {"speakerId": speaker_id, "name": entry.get("displayName") or names.get(speaker_id) or speaker_id}
    return table


def verify_assignment(rows: list[dict], labels: dict[str, str], table: dict[str, dict]) -> None:
    """The recovered label must reproduce every speakerId in the run, or this run was not built by
    assign_speakers.py and a label mapping cannot be applied to it safely."""
    mismatches = [row["id"] for row in rows
                  if labels.get(row["id"]) in table and table[labels[row["id"]]]["speakerId"] != row.get("speakerId")]
    unknown = sorted({label for label in labels.values() if label not in table})
    if unknown:
        raise SystemExit(f"diarization labels without a mapping entry: {', '.join(unknown)}")
    if mismatches:
        sample = ", ".join(mismatches[:5])
        raise SystemExit(f"{len(mismatches)} sentence(s) do not match their diarization label ({sample}…); "
                         "rerun assign_speakers.py instead of confirming a mapping against this table")


def samples_for(label: str, rows: list[dict], labels: dict[str, str], slices: Path, count: int = 2) -> list[dict]:
    """Up to two clean lines of one label, spread apart: the reviewer has to hear the label in
    different parts of the episode, not twice in the first half minute."""
    candidates = []
    for row in rows:
        if labels.get(row["id"]) != label or not (slices / f"{row['id']}.wav").is_file():
            continue
        seconds = float(row["end"]) - float(row["start"])
        if seconds < 1.5 or seconds > 20:
            continue
        candidates.append({"id": row["id"], "start": float(row["start"]), "english": row["english"],
                           "audio": f"slices/{row['id']}.wav"})
    picked = candidates[:1]
    for candidate in candidates[1:]:
        if len(picked) >= count:
            break
        if candidate["start"] - picked[-1]["start"] >= 300:
            picked.append(candidate)
    for candidate in candidates:
        if len(picked) >= count:
            break
        if candidate not in picked:
            picked.append(candidate)
    return [{"id": item["id"], "english": item["english"], "audio": item["audio"]} for item in picked]


def build_gate_data(rows: list[dict], labels: dict[str, str], table: dict[str, dict], segments: list[dict],
                    slices: Path, min_share: float) -> dict:
    order = []
    for segment in segments:
        label = str(segment["speaker_id"])
        if label not in order:
            order.append(label)
    label_seconds = collections.Counter()
    for segment in segments:
        label_seconds[str(segment["speaker_id"])] += max(0.0, segment["end_time"] - segment["start_time"])
    by_speaker = collections.Counter(row.get("speakerId") for row in rows)
    seconds_by_speaker = collections.Counter()
    for row in rows:
        seconds_by_speaker[row.get("speakerId")] += float(row["end"]) - float(row["start"])
    to_check = []
    for index, row in enumerate(rows):
        if row.get("speakerReview") != "check" and float(row.get("speakerShare") or 1.0) >= min_share:
            continue
        to_check.append({"id": row["id"], "start": round(float(row["start"]), 3), "english": row["english"],
                         "share": round(float(row.get("speakerShare") or 0.0), 3), "proposed": row.get("speakerId"),
                         "audio": f"slices/{row['id']}.wav",
                         "before": rows[index - 1]["english"] if index else None,
                         "after": rows[index + 1]["english"] if index + 1 < len(rows) else None})
    speakers = []
    for speaker_id in dict.fromkeys(table[label]["speakerId"] for label in order):
        speakers.append({"id": speaker_id, "name": table[next(label for label in order if table[label]["speakerId"] == speaker_id)]["name"]})
    data = {"speakers": speakers, "minShare": min_share, "sentenceCount": len(rows),
            "bySpeaker": [{"speakerId": speaker_id, "sentences": by_speaker[speaker_id],
                           "seconds": round(seconds_by_speaker[speaker_id], 1)} for speaker_id in by_speaker],
            "labels": [{"label": label, "proposed": table[label]["speakerId"], "seconds": round(label_seconds[label], 1),
                        "samples": samples_for(label, rows, labels, slices)} for label in order],
            "toCheck": to_check}
    return data


# ---- production record and kickoff (the overview and the ETA read these)
def register(work_root: Path, production: str, run: Path, *, segments: Path | None = None, speaker_map: Path | None = None,
             page: dict | None = None, locales: list[str] | None = None, sunday: str | None = None,
             title: str | None = None, speaker: str | None = None, page_id: str | None = None,
             rehearsal: bool = False) -> dict:
    store = review_gates.Store(work_root)
    folder = store.production_dir(production)
    existing = read_json(folder / "production.json")
    if existing:
        return existing
    setup = read_json(run / "setup.json", {}) or {}
    resolved = resolve_paths(run) if not (segments and speaker_map) else {"segments": segments.resolve(), "speakerMap": speaker_map.resolve()}
    if segments:
        resolved["segments"] = segments.resolve()
    if speaker_map:
        resolved["speakerMap"] = speaker_map.resolve()
    page = page or {}
    locales = locales or page.get("locales") or setup.get("locales") or ["zh-Hans"]
    runs = {}
    for locale in locales:
        suffix = LOCALE_SUFFIX.get(locale, locale)
        candidate = run if suffix == run.name.rsplit("-", 1)[-1] else run.parent / f"{production}-{suffix}"
        if not (candidate / "sentences.jsonl").is_file():
            raise SystemExit(f"no run for {locale}: {candidate}/sentences.jsonl is missing")
        runs[locale] = str(candidate.resolve())
    rows = read_jsonl(Path(runs[locales[0]]) / "sentences.jsonl")
    record = {"schemaVersion": "sentence-first-review-production-v1", "production": production, "kind": "podcast",
              "rehearsal": bool(rehearsal), "createdAt": review_gates.now_iso(),
              "episode": {"sunday": sunday or page.get("sunday") or setup.get("decisions", {}).get("sunday"),
                          "title": title or page.get("title") or setup.get("decisions", {}).get("title"),
                          "speaker": speaker or page.get("speaker")},
              "pageId": page_id or page.get("pageId"), "primaryLocale": locales[0], "runs": runs,
              "segments": str(resolved["segments"]), "speakerMap": str(resolved["speakerMap"]),
              "stages": {}, "notices": {}, "reminders": {}, "state": "running", "worker": {}}
    store.write_production(record)
    review_gates.write_json(folder / "kickoff.json", {
        "schemaVersion": "sentence-first-review-kickoff-v1", "production": production,
        "decisions": {"locales": locales, "speakers": record["episode"]["speaker"],
                      "sentences": len(rows), "pageId": record["pageId"]}})
    log(store, production, "production.registered", run=str(run), locales=locales)
    return record


def log(store: review_gates.Store, production: str, event: str, **fields) -> None:
    path = store.production_dir(production) / "events.ndjson"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"at": review_gates.now_iso(), "event": event, **fields}, ensure_ascii=False) + "\n")


def journal(store: review_gates.Store, production: str, stage: str, event: str, waiting_on: str | None = None) -> None:
    try:
        run_journal.append(store.production_dir(production), stage, event, waiting_on=waiting_on)
    except Exception as exc:  # noqa: BLE001 - a journal failure never blocks a review
        log(store, production, "journal.failed", stage=stage, error=type(exc).__name__)


def review_base() -> str | None:
    local = read_json(SUPPORT / "local.json", {}) or {}
    base = local.get("cloudReviewBaseUrl") or local.get("reviewBaseUrl")
    if base:
        return str(base).rstrip("/")
    if local.get("port"):
        try:
            import review_gate_server
            name = review_gate_server.tailnet_name()
        except Exception:  # noqa: BLE001
            name = None
        if name:
            return f"https://{name}:{local['port']}"
    return None


def record_notice(store: review_gates.Store, record: dict, event: str, *, send: bool, once: str | None = None,
                  **fields) -> dict | None:
    """Record the notice the page and the hub expect; only `send` puts it on a phone or mailbox."""
    try:
        built = notices.build(event, production=record["production"], rehearsal=bool(record.get("rehearsal")), **fields)
    except Exception as exc:  # noqa: BLE001
        log(store, record["production"], "notice.failed", noticeEvent=event, error=type(exc).__name__)
        return None
    key = once or built["key"]
    if key in record.setdefault("notices", {}):
        return built
    delivered, channels = False, []
    if send:
        try:
            message = notices.to_message(built)
            results = notify.Notifier(notify.keychain_keys(), mail=notify.configured_mail()).send(message)
            delivered = notify.delivered(results) or bool(results.get("printed"))
            channels = sorted(name for name, ok in results.items() if ok)
        except Exception as exc:  # noqa: BLE001
            log(store, record["production"], "notice.failed", noticeEvent=event, error=type(exc).__name__)
    record["notices"][key] = {"at": review_gates.now_iso(), "event": event, "level": built["level"],
                              "delivered": delivered, "channels": channels, "attempts": 1}
    store.write_production(record)
    log(store, record["production"], "notice", key=key, level=built["level"], delivered=delivered)
    return built


def open_speakers(work_root: Path, production: str, *, min_share: float | None = None, send_notice: bool = False) -> dict:
    store = review_gates.Store(work_root)
    record = store.production(production)
    existing = read_json(store.gate_dir(production, SPEAKER_GATE) / "gate.json")
    if existing and existing["state"] == "applied":
        return {"production": production, "gate": SPEAKER_GATE, "revision": existing["revision"], "state": "applied",
                "reopened": False, "summary": existing.get("summary")}
    folder = store.production_dir(production)
    run = Path(record["runs"][record.get("primaryLocale") or "zh-Hans"])
    rows = read_jsonl(run / "sentences.jsonl")
    segments_file, mapping_file = Path(record["segments"]), Path(record["speakerMap"])
    raw = read_json(segments_file) or {}
    segments = [segment for segment in (raw if isinstance(raw, list) else raw.get("segments") or []) if segment.get("speaker_id") is not None]
    if not segments:
        raise SystemExit(f"{segments_file}: no diarization segments with a speaker_id")
    mapping = (read_json(mapping_file) or {}).get("mapping") or {}
    if not mapping:
        raise SystemExit(f"{mapping_file}: no mapping")
    clip = read_json(run / "clip.json", {}) or {}
    media_start = float(clip.get("mediaStart") or 0.0)
    names = registry_names()
    table = speaker_table(mapping, names)
    labels = compute_labels(rows, segments, media_start)
    verify_assignment(rows, labels, table)
    min_share = float(min_share if min_share is not None else (read_json(run / "speakers.json", {}) or {}).get("minShare") or 0.8)
    data = build_gate_data(rows, labels, table, segments, run / "slices", min_share)

    located = paths(work_root, production)
    media, evidence = located["media"], located["evidence"]
    media.mkdir(parents=True, exist_ok=True)
    evidence.mkdir(parents=True, exist_ok=True)
    wanted = sorted({item["audio"] for label in data["labels"] for item in label["samples"]} | {row["audio"] for row in data["toCheck"]})
    missing = [relative for relative in wanted if not (run / relative).is_file()]
    if missing:
        raise SystemExit(f"{run}/slices is missing {len(missing)} clip(s): {', '.join(missing[:5])}")
    for relative in wanted:
        target = media / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(run / relative, target)

    review_gates.write_json(located["labels"], {
        "schemaVersion": LABELS_SCHEMA, "run": str(run), "mediaStart": media_start, "minShare": min_share,
        "sentencesJsonlSha256": sha256_file(run / "sentences.jsonl"), "labels": labels})
    bindings = {"sentencesJsonlSha256": sha256_file(run / "sentences.jsonl"),
                "segmentsJsonSha256": sha256_file(segments_file),
                "speakerMapJsonSha256": sha256_file(mapping_file),
                "sentenceLabelsSha256": sha256_file(located["labels"])}
    prior = read_json(store.gate_dir(production, SPEAKER_GATE) / "gate.json")
    gate = store.open_gate(production, gate_id=SPEAKER_GATE, kind="speakers", title=T("讲员确认", "Speaker check"),
                           bindings=bindings, data=data, assets_root=media,
                           summary=T(f"{len(data['toCheck'])} 句需要确认 · {len(data['speakers'])} 位讲员 · {len(data['labels'])} 个标签",
                                     f"{len(data['toCheck'])} sentences to check · {len(data['speakers'])} speakers · {len(data['labels'])} labels"))
    fresh = not prior or gate["revision"] != prior.get("revision")
    if fresh and gate["state"] == "open":
        record["stages"][SPEAKER_GATE] = {"state": "waiting", "at": review_gates.now_iso()}
        store.write_production(record)
        journal(store, production, SPEAKER_GATE, "started")
        journal(store, production, SPEAKER_GATE, "waiting", waiting_on="speaker mapping")
        record_notice(store, record, "gate.opened", send=send_notice, kind="speakers", gate_id=SPEAKER_GATE,
                      revision=gate["revision"], toCheck=len(data["toCheck"]),
                      url=page_url(production, SPEAKER_GATE))
    elif gate["state"] in ("applied", "submitted"):
        record["stages"][SPEAKER_GATE] = {"state": "done" if gate["state"] == "applied" else "waiting", "at": review_gates.now_iso()}
        store.write_production(record)
    return {"production": production, "gate": gate["gateId"], "revision": gate["revision"], "state": gate["state"],
            "labels": len(data["labels"]), "toCheck": len(data["toCheck"]), "bindings": bindings, "media": str(media)}


def page_url(production: str, gate_id: str) -> str | None:
    base = review_base()
    return f"{base}/speakers.html?production={production}&gate={gate_id}" if base else None


# ---- applying the decision
def _sha(path: Path) -> str:
    return sha256_file(path)


def _link(source: Path, target: Path) -> None:
    """A review copy of a run media file: hardlink on the same volume, never a second big file."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        return
    try:
        os.link(source, target)
    except OSError:
        shutil.copyfile(source, target)


def _wav_seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as handle:
        return handle.getnframes() / float(handle.getframerate())


def _probe_seconds(path: Path) -> float:
    result = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                            capture_output=True, text=True, check=False)
    return float(result.stdout.strip() or 0.0)


def _rows(run: Path) -> list[dict]:
    return read_jsonl(run / "sentences.jsonl")


def _translations(run: Path) -> dict[str, dict]:
    path = run / "translations.jsonl"
    rows = read_jsonl(path) if path.is_file() else []
    return {row["id"]: row for row in rows}


def _voice_label(record: dict) -> str:
    return (record.get("episode") or {}).get("speaker") or "播客讲员"


def _run_for(record: dict, locale: str) -> Path:
    return Path(record["runs"][locale])


def open_english(work_root: Path, production: str, *, send_notice: bool = False) -> dict:
    """Open the English table page for a sentence-first podcast run.

    The rows and slices are the run's own sentence table; approving records the reviewer's edits
    and writes a receipt. The page is the same one the weekly driver uses."""
    store = review_gates.Store(work_root)
    record = store.production(production)
    locale = record.get("primaryLocale") or "zh-Hans"
    run = _run_for(record, locale)
    rows = _rows(run)
    clip = read_json(run / "clip.json", {}) or {}
    setup = read_json(run / "setup.json", {}) or {}
    media = (setup.get("inputs") or {}).get("media")
    start = float(clip.get("windowStart") or 0.0)
    end = round(start + max(float(row["end"]) for row in rows), 3) if rows else start
    summary = {"fileName": Path(media).name if media else record["production"],
               "durationSeconds": round(end - start, 3),
               "window": {"start": start, "end": end},
               "transcription": "gpt-transcribe 文字 + 词级时间对齐（见本期 Layer 1 记录）；播客双讲员",
               "transcriptionEn": "gpt-transcribe text with aligned word timings (see this episode's Layer 1 record); two podcast speakers"}
    data = {"summary": summary, "rows": [
        {"id": row["id"], "start": round(float(row["start"]), 3), "end": round(float(row["end"]), 3),
         "seconds": round(float(row["end"]) - float(row["start"]), 3), "english": row["english"],
         "flags": [], "before": rows[index - 1]["english"] if index else None,
         "audio": f"slices/{row['id']}.wav"} for index, row in enumerate(rows)],
        "video": None}
    media_dir = paths(work_root, production)["folder"] / "media" / "english"
    for row in rows:
        source = run / "slices" / f"{row['id']}.wav"
        if not source.is_file():
            raise SystemExit(f"{source} is missing; the English page needs every slice")
        _link(source, media_dir / "slices" / f"{row['id']}.wav")
    bindings = {"sentencesJsonlSha256": _sha(run / "sentences.jsonl"),
                "clipJsonSha256": _sha(run / "clip.json") if (run / "clip.json").is_file() else _sha(run / "sentences.jsonl")}
    gate = store.open_gate(production, gate_id=ENGLISH_GATE, kind="english", title=T("英文表批准", "English transcript approval"),
                           bindings=bindings, data=data, assets_root=media_dir,
                           summary=T(f"{len(rows)} 句；播客双讲员", f"{len(rows)} sentences; two speakers"))
    record.setdefault("stages", {})[ENGLISH_GATE] = {"state": "waiting", "at": review_gates.now_iso()}
    store.write_production(record)
    journal(store, production, ENGLISH_GATE, "started")
    journal(store, production, ENGLISH_GATE, "waiting", waiting_on="English table")
    record_notice(store, record, "gate.opened", send=send_notice, kind="english", gate_id=ENGLISH_GATE,
                  revision=gate["revision"], units=len(rows), flagged=0, minutes=max(5, round(len(rows) / 20)),
                  url=page_url_for(production, ENGLISH_GATE, "english.html"))
    return {"production": production, "gate": ENGLISH_GATE, "revision": gate["revision"], "state": gate["state"], "rows": len(rows)}


def page_url_for(production: str, gate_id: str, page: str) -> str | None:
    base = review_base()
    return f"{base}/{page}?production={production}&gate={gate_id}" if base else None


def apply_english(work_root: Path, production: str, item: dict, *, dry_run: bool = False, send_notice: bool = False) -> dict:
    store = review_gates.Store(work_root)
    record = store.production(production)
    decision = item["decision"]
    if decision["gateId"] != ENGLISH_GATE:
        raise Failed(T("这个审核任务不是英文表", "This gate is not the English table"))
    primary = _run_for(record, record.get("primaryLocale") or "zh-Hans")
    current = {"sentencesJsonlSha256": _sha(primary / "sentences.jsonl"),
               "clipJsonSha256": _sha(primary / "clip.json") if (primary / "clip.json").is_file() else _sha(primary / "sentences.jsonl")}
    if decision["bindings"] != current:
        raise Stale(T("英文表在提交后变了", "The English table changed after the decision"))
    runs = {locale: Path(path) for locale, path in record["runs"].items()}
    if any(_sha(run / "sentences.jsonl") != current["sentencesJsonlSha256"] for run in runs.values()):
        raise Failed(T("各语言的句表不一致", "The locale runs no longer share the sentence table"))
    payload = decision["payload"] or {}
    edits = payload.get("edits") or {}
    replace = {str(key): str(value) for key, value in (edits.get("replace") or {}).items()}
    merges = {str(value) for value in (edits.get("mergeWithPrevious") or [])}
    drops = {str(value) for value in (edits.get("drop") or [])}
    source_rows = read_jsonl(primary / "sentences.jsonl")
    rows, changed = [], 0
    for row in source_rows:
        if row["id"] in drops:
            changed += 1
            continue
        row = dict(row)
        if row["id"] in replace:
            row["english"] = replace[row["id"]]
            changed += 1
        if row["id"] in merges:
            if not rows:
                raise Failed(T("第一句不能并入上一句", "The first sentence cannot merge into a previous one"))
            rows[-1]["english"] = rows[-1]["english"].rstrip() + " " + row["english"].lstrip()
            rows[-1]["end"] = row["end"]
            changed += 1
            continue
        rows.append(row)
    for row in rows:
        row["end"] = float(row["end"])
        row["start"] = float(row["start"])
    receipt = {"schemaVersion": "sentence-first-english-review-v1", "production": production, "pageId": record.get("pageId"),
               "humanApproval": not record.get("rehearsal"), "rehearsal": bool(record.get("rehearsal")),
               "reviewer": item["reviewer"], "approvedAt": item["receivedAt"], "decisionId": item["decisionId"],
               "bindings": current, "edits": {"replace": replace, "mergeWithPrevious": sorted(merges), "drop": sorted(drops)},
               "sentencesBefore": len(source_rows), "sentencesAfter": len(rows), "changedUnits": changed,
               "approval": payload.get("approval") or {}, "note": decision.get("note") or "",
               "rebuiltDownstream": False}
    summary = {"production": production, "decisionId": item["decisionId"], "before": len(source_rows), "after": len(rows),
               "changed": changed, "dryRun": dry_run}
    if dry_run:
        return summary
    for run in runs.values():
        write_jsonl(run / "sentences.jsonl", rows)
        if merges or drops:
            (run / "review").mkdir(exist_ok=True)
            review_gates.write_json(run / "review" / "english-rebuild-required.json",
                                    {"reason": "英文表在审核页上并句/删句，切片与口播稿需要重建", "decisionId": item["decisionId"],
                                     "mergeWithPrevious": sorted(merges), "drop": sorted(drops)})
    located = paths(work_root, production)
    located["receipts"].mkdir(parents=True, exist_ok=True)
    receipt_path = located["receipts"] / f"{ENGLISH_GATE}-{item['decisionId']}.json"
    review_gates.write_json(receipt_path, receipt)
    record.setdefault("stages", {})[ENGLISH_GATE] = {"state": "done", "at": review_gates.now_iso()}
    store.write_production(record)
    store.record_outcome(production, decision["gateId"], item["decisionId"], "applied", receipt_sha256=_sha(receipt_path),
                         next_stage=T("英文表已批准，可以开始翻译", "the English table is approved; translation can start"))
    journal(store, production, ENGLISH_GATE, "resumed")
    journal(store, production, ENGLISH_GATE, "finished")
    summary.update(receipt=str(receipt_path), receiptSha256=_sha(receipt_path))
    return summary


def open_track(work_root: Path, production: str, locale: str, *, send_notice: bool = False) -> dict:
    """Open the whole-track page for one locale. The track is the run's own review MP3; the
    rows carry each sentence's translation and source audio, and the page measures listening."""
    store = review_gates.Store(work_root)
    record = store.production(production)
    run = _run_for(record, locale)
    sentences = {row["id"]: row for row in _rows(run)}
    translations = _translations(run)
    review = read_json(run / "review.json", {}) or {}
    revisions = review.get("revisions") or {}
    track_wav, review_mp3 = run / "track.wav", run / "review.mp3"
    if not track_wav.is_file() or not review_mp3.is_file():
        raise SystemExit(f"{run}: track.wav and review.mp3 are required for the track page")
    seconds = round(_wav_seconds(track_wav), 3)
    preview = run / "dub-preview-640.mp4"
    rows = []
    tts = run / "tts"
    for identifier, sentence in sentences.items():
        translation = translations.get(identifier, {})
        revision = revisions.get(identifier) or {}
        dub = tts / f"{identifier}.wav"
        if not dub.is_file():
            raise SystemExit(f"{dub} is missing; the track page needs each sentence's dub audio")
        rows.append({"id": identifier, "start": round(float(sentence["start"]), 3),
                     "dur": round(float(sentence["end"]) - float(sentence["start"]), 3),
                     "target": revision.get("target") or translation.get("target") or "",
                     "english": sentence["english"], "spoken": revision.get("target") or None,
                     "speaker": sentence.get("speakerId"),
                     "flags": ["revised"] if revision else [],
                     "source": f"slices/{identifier}.wav", "dub": f"dub/{identifier}.wav"})
    track = {"seconds": seconds, "audio": "review.mp3", "voice": _voice_label(record),
             "trackWavSha256": _sha(track_wav)}
    if preview.is_file():
        track["video"] = "dub-preview-640.mp4"
    data = {"locale": locale, "track": track, "sync": {"mode": "independent"}, "previous": None, "rows": rows}
    media_dir = paths(work_root, production)["folder"] / "media" / f"track-{locale}"
    _link(review_mp3, media_dir / "review.mp3")
    if preview.is_file():
        _link(preview, media_dir / "dub-preview-640.mp4")
    for identifier in sentences:
        source = run / "slices" / f"{identifier}.wav"
        if source.is_file():
            _link(source, media_dir / "slices" / f"{identifier}.wav")
        _link(run / "tts" / f"{identifier}.wav", media_dir / "dub" / f"{identifier}.wav")
    bindings = {"trackWavSha256": _sha(track_wav), "reviewMp3Sha256": _sha(review_mp3),
                "translationsJsonlSha256": _sha(run / "translations.jsonl") if (run / "translations.jsonl").is_file() else _sha(track_wav),
                "sentencesJsonlSha256": _sha(run / "sentences.jsonl")}
    gate_id = TRACK_GATE.format(locale)
    gate = store.open_gate(production, gate_id=gate_id, kind="track", locale=locale, title=T("整轨听审", "Audio track review"),
                           bindings=bindings, data=data, assets_root=media_dir,
                           summary=T(f"{seconds / 60:.1f} 分钟，{len(rows)} 句", f"{seconds / 60:.1f} minutes, {len(rows)} sentences"))
    record.setdefault("stages", {})[gate_id] = {"state": "waiting", "at": review_gates.now_iso()}
    store.write_production(record)
    journal(store, production, gate_id, "started")
    journal(store, production, gate_id, "waiting", waiting_on="whole-track review")
    record_notice(store, record, "gate.opened", send=send_notice, kind="track", gate_id=gate_id, locale=locale,
                  revision=gate["revision"], trackMinutes=round(seconds / 60), flagged=sum(1 for row in rows if row["flags"]),
                  maxLag=0, url=page_url_for(production, gate_id, "track.html"))
    return {"production": production, "gate": gate_id, "revision": gate["revision"], "state": gate["state"],
            "seconds": seconds, "rows": len(rows)}


def apply_track(work_root: Path, production: str, item: dict, *, dry_run: bool = False, send_notice: bool = False) -> dict:
    store = review_gates.Store(work_root)
    record = store.production(production)
    decision = item["decision"]
    locale = decision.get("locale") or (decision["gateId"].split("l3.review.", 1)[-1])
    run = _run_for(record, locale)
    gate = store.gate(production, decision["gateId"])
    current = {"trackWavSha256": _sha(run / "track.wav"), "reviewMp3Sha256": _sha(run / "review.mp3"),
               "translationsJsonlSha256": _sha(run / "translations.jsonl") if (run / "translations.jsonl").is_file() else _sha(run / "track.wav"),
               "sentencesJsonlSha256": _sha(run / "sentences.jsonl")}
    if decision["bindings"] != current or gate["bindings"] != current:
        raise Stale(T("音轨、译文或句表在提交后变了", "The track, translation or sentence table changed after the decision"))
    payload = decision["payload"] or {}
    located = paths(work_root, production)
    if decision["verdict"] == "changes_requested":
        located["folder"].joinpath("repair-requests").mkdir(parents=True, exist_ok=True)
        request_path = located["folder"] / "repair-requests" / f"{locale}-{item['decisionId']}.json"
        review_gates.write_json(request_path, {"schemaVersion": "sentence-first-repair-request-v1", "production": production,
                                               "locale": locale, "decisionId": item["decisionId"], "reviewer": item["reviewer"],
                                               "issueIds": payload.get("issueIds") or [], "rows": payload.get("rows") or {},
                                               "listening": payload.get("listening") or {}, "note": decision.get("note") or "",
                                               "trackWavSha256": current["trackWavSha256"]})
        record.setdefault("stages", {})[decision["gateId"]] = {"state": "changes_requested", "at": review_gates.now_iso()}
        store.write_production(record)
        store.record_outcome(production, decision["gateId"], item["decisionId"], "applied",
                             next_stage=T("按退回意见改句并重配这些句，然后重开本节", "fix the sentences and re-render, then reopen this step"))
        return {"production": production, "decisionId": item["decisionId"], "outcome": "changes_requested", "request": str(request_path)}
    receipt = {"schemaVersion": "sentence-first-track-review-v1", "production": production, "pageId": record.get("pageId"),
               "locale": locale, "humanApproval": not record.get("rehearsal"), "rehearsal": bool(record.get("rehearsal")),
               "reviewer": item["reviewer"], "approvedAt": item["receivedAt"], "decisionId": item["decisionId"],
               "bindings": current, "reviewMode": (payload.get("listening") or {}).get("mode"),
               "listening": payload.get("listening") or {}, "approval": payload.get("approval") or {},
               "issueIds": payload.get("issueIds") or [], "issueRows": payload.get("rows") or {},
               "note": decision.get("note") or ""}
    if dry_run:
        return {"production": production, "decisionId": item["decisionId"], "dryRun": True}
    located["receipts"].mkdir(parents=True, exist_ok=True)
    receipt_path = located["receipts"] / f"{decision['gateId']}-{item['decisionId']}.json"
    review_gates.write_json(receipt_path, receipt)
    record.setdefault("stages", {})[decision["gateId"]] = {"state": "done", "at": review_gates.now_iso()}
    store.write_production(record)
    store.record_outcome(production, decision["gateId"], item["decisionId"], "applied", receipt_sha256=_sha(receipt_path),
                         next_stage=T("这条音轨已通过", "this track is approved"))
    journal(store, production, decision["gateId"], "resumed")
    journal(store, production, decision["gateId"], "finished")
    return {"production": production, "decisionId": item["decisionId"], "receipt": str(receipt_path)}


def open_publish(work_root: Path, production: str, intent_file: Path, *, send_notice: bool = False) -> dict:
    """Open the publish authorization page from a prepared intent JSON. The page shows the
    intent, the seven deliverables and the deployments; authorization is recorded, never run
    from here (the agent runs sfa_publish afterwards)."""
    store = review_gates.Store(work_root)
    record = store.production(production)
    intent_path = Path(intent_file).resolve()
    intent = read_json(intent_path) or {}
    for key in ("intent", "page", "preconditions", "deliverables", "deployments", "afterPublish"):
        if key not in intent:
            raise SystemExit(f"{intent_path}: missing {key!r}")
    data = {key: intent[key] for key in ("intent", "page", "preconditions", "deliverables", "deployments", "afterPublish")}
    located = paths(work_root, production)
    located["folder"].mkdir(parents=True, exist_ok=True)
    stored_intent = located["folder"] / "publish-intent.json"
    shutil.copyfile(intent_path, stored_intent)
    bindings = {"intentJsonSha256": _sha(stored_intent)}
    gate = store.open_gate(production, gate_id=PUBLISH_GATE, kind="publish", title=T("发布授权", "Publish authorization"),
                           bindings=bindings, data=data,
                           summary=T(f"{data['intent'].get('pageId')} · {len(data['deployments'])} 次部署",
                                     f"{data['intent'].get('pageId')} · {len(data['deployments'])} deployments"))
    record.setdefault("stages", {})[PUBLISH_GATE] = {"state": "waiting", "at": review_gates.now_iso()}
    store.write_production(record)
    journal(store, production, PUBLISH_GATE, "started")
    journal(store, production, PUBLISH_GATE, "waiting", waiting_on="publish authorization")
    record_notice(store, record, "gate.opened", send=send_notice, kind="publish", gate_id=PUBLISH_GATE,
                  revision=gate["revision"], pageId=data["intent"].get("pageId"), deployments=len(data["deployments"]),
                  url=page_url_for(production, PUBLISH_GATE, "publish.html"))
    return {"production": production, "gate": PUBLISH_GATE, "revision": gate["revision"], "state": gate["state"]}


def apply_publish(work_root: Path, production: str, item: dict, *, dry_run: bool = False, send_notice: bool = False) -> dict:
    store = review_gates.Store(work_root)
    record = store.production(production)
    decision = item["decision"]
    located = paths(work_root, production)
    intent_file = located["folder"] / "publish-intent.json"
    if not intent_file.is_file():
        raise Failed(T("找不到发布意图文件", "the publish intent file is missing"))
    current = {"intentJsonSha256": _sha(intent_file)}
    gate = store.gate(production, PUBLISH_GATE)
    if decision["bindings"] != current or gate["bindings"] != current:
        raise Stale(T("发布意图在提交后变了", "The publish intent changed after the decision"))
    payload = decision["payload"] or {}
    if decision["verdict"] == "changes_requested":
        store.record_outcome(production, PUBLISH_GATE, item["decisionId"], "applied",
                             next_stage=T("暂不发布；准备好的文件保留", "hold the publish; prepared files are kept"))
        record.setdefault("stages", {})[PUBLISH_GATE] = {"state": "changes_requested", "at": review_gates.now_iso()}
        store.write_production(record)
        return {"production": production, "decisionId": item["decisionId"], "outcome": "changes_requested"}
    receipt = {"schemaVersion": "sentence-first-publish-authorization-v1", "production": production,
               "humanApproval": not record.get("rehearsal"), "rehearsal": bool(record.get("rehearsal")),
               "reviewer": item["reviewer"], "authorizedAt": item["receivedAt"], "decisionId": item["decisionId"],
               "bindings": current, "intentId": payload.get("intentId"), "pageId": payload.get("pageId"),
               "environment": payload.get("environment"), "authorizedDeployments": payload.get("authorizedDeployments") or [],
               "acknowledgedOtherPageChanges": payload.get("acknowledgedOtherPageChanges") or [],
               "note": decision.get("note") or ""}
    if dry_run:
        return {"production": production, "decisionId": item["decisionId"], "dryRun": True}
    located["receipts"].mkdir(parents=True, exist_ok=True)
    receipt_path = located["receipts"] / f"{PUBLISH_GATE}-{item['decisionId']}.json"
    review_gates.write_json(receipt_path, receipt)
    record.setdefault("stages", {})[PUBLISH_GATE] = {"state": "done", "at": review_gates.now_iso()}
    store.write_production(record)
    store.record_outcome(production, PUBLISH_GATE, item["decisionId"], "applied", receipt_sha256=_sha(receipt_path),
                         next_stage=T("按授权的部署清单发布", "publish the authorized deployments"))
    journal(store, production, PUBLISH_GATE, "resumed")
    journal(store, production, PUBLISH_GATE, "finished")
    return {"production": production, "decisionId": item["decisionId"], "receipt": str(receipt_path)}


def apply_speakers(work_root: Path, production: str, item: dict, *, dry_run: bool = False, send_notice: bool = False) -> dict:
    store = review_gates.Store(work_root)
    record = store.production(production)
    decision = item["decision"]
    if decision["gateId"] != SPEAKER_GATE:
        raise Failed(T("这个审核任务不是讲员确认", "This gate is not the speaker check"))
    located = paths(work_root, production)
    labels_file = located["labels"]
    labels_doc = read_json(labels_file) or {}
    labels = labels_doc.get("labels") or {}
    if not labels:
        raise Failed(T("找不到逐句标签证据", "the per-sentence label evidence is missing"))
    gate = store.gate(production, decision["gateId"])
    data = read_json(store.gate_dir(production, decision["gateId"]) / "data.json")
    if not isinstance(data, dict) or not data.get("labels") or not data.get("speakers"):
        raise Failed(T("审核任务的数据不完整", "The gate has no page data"))
    run = Path(record["runs"][record.get("primaryLocale") or "zh-Hans"])
    current = {"sentencesJsonlSha256": sha256_file(run / "sentences.jsonl"),
               "segmentsJsonSha256": sha256_file(Path(record["segments"])),
               "speakerMapJsonSha256": sha256_file(Path(record["speakerMap"])),
               "sentenceLabelsSha256": sha256_file(labels_file)}
    if decision["bindings"] != current or gate["bindings"] != current:
        raise Stale(T("句表、区分结果或映射在提交后变了", "The sentence table, the diarization or the mapping changed after the decision was submitted"))
    table = {label["label"]: label["proposed"] for label in data["labels"]}
    known = {speaker["id"] for speaker in data["speakers"]}
    payload = decision["payload"] or {}
    mapping = dict(table)
    for label, speaker_id in (payload.get("mapping") or {}).items():
        if label in mapping:
            mapping[label] = speaker_id
    if set(mapping) != set(table):
        raise Failed(T("映射没有覆盖全部讲员标签", "The mapping does not cover every diarization label"))
    if any(speaker not in known for speaker in mapping.values()):
        raise Failed(T("映射里出现了不认识的讲员", "The mapping names a speaker that is not in this review"))
    if len(set(mapping.values())) != len(mapping):
        raise Failed(T("两个标签不能对应同一位讲员", "Two labels cannot map to the same speaker"))
    overrides = payload.get("sentences") or {}
    to_check = {row["id"] for row in data["toCheck"]}
    if set(overrides) - to_check:
        raise Failed(T("标出的句子不在待确认列表里", "A marked sentence is not on the list to check"))
    if any(speaker not in known for speaker in overrides.values()):
        raise Failed(T("句子归属里出现了不认识的讲员", "A sentence names a speaker that is not in this review"))
    runs = {locale: Path(path) for locale, path in record["runs"].items()}
    primary = run / "sentences.jsonl"
    if any(sha256_file(candidate / "sentences.jsonl") != sha256_file(primary) for candidate in runs.values()):
        raise Failed(T("各语言的句子表不一致，不能只改一份", "The locale runs no longer share the sentence table"))
    rows, changed, defaulted, counts = [], 0, 0, collections.Counter()
    for row in read_jsonl(primary):
        label = labels.get(row["id"])
        if label not in mapping:
            raise Failed(T(f"句子 {row['id']} 没有区分标签", f"sentence {row['id']} has no diarization label"))
        speaker_id = overrides.get(row["id"]) or mapping[label]
        if row["id"] in to_check:
            if speaker_id == row.get("speakerId"):
                defaulted += 1
            else:
                changed += 1
        if speaker_id != row.get("speakerId"):
            row["speakerId"] = speaker_id
        if row["id"] in to_check:
            row.pop("speakerReview", None)
        counts[speaker_id] += 1
        rows.append(row)
    totals = {speaker["id"]: speaker["name"] for speaker in data["speakers"]}
    receipt = {"schemaVersion": RECEIPT_SCHEMA, "production": production, "pageId": record.get("pageId"),
               "humanApproval": not record.get("rehearsal"), "rehearsal": bool(record.get("rehearsal")),
               "reviewScope": "speaker_mapping", "reviewer": item["reviewer"], "approvedAt": item["receivedAt"],
               "decisionId": item["decisionId"], "gateRevision": gate["revision"], "bindings": current,
               "mapping": mapping, "speakerNames": {key: totals.get(key, key) for key in set(mapping.values())},
               "sentencesTotal": len(rows), "sentencesChanged": changed, "sentencesDefaulted": defaulted,
               "sentencesToCheck": len(to_check), "bySpeaker": dict(counts),
               "approval": {**(payload.get("approval") or {}), "changedUnits": changed, "defaultedUnits": defaulted},
               "note": decision.get("note") or "",
               "runs": [str(candidate) for candidate in runs.values()]}
    summary = {"production": production, "decisionId": item["decisionId"], "changed": changed, "defaulted": defaulted,
               "toCheck": len(to_check), "bySpeaker": dict(counts), "mapping": mapping, "dryRun": dry_run}
    if dry_run:
        return summary
    for candidate in runs.values():
        write_jsonl(candidate / "sentences.jsonl", rows)
    located["receipts"].mkdir(parents=True, exist_ok=True)
    receipt_path = located["receipts"] / f"{SPEAKER_GATE}-{item['decisionId']}.json"
    review_gates.write_json(receipt_path, receipt)
    receipt_sha = sha256_file(receipt_path)
    journal(store, production, SPEAKER_GATE, "resumed")
    journal(store, production, SPEAKER_GATE, "finished")
    record["stages"][SPEAKER_GATE] = {"state": "done", "at": review_gates.now_iso()}
    store.write_production(record)
    store.record_outcome(production, decision["gateId"], item["decisionId"], "applied", receipt_sha256=receipt_sha,
                         next_stage=T("按确认的讲员开始翻译和配音", "translation and dubbing start with the confirmed speakers"))
    record_notice(store, record, "decision.applied", send=send_notice, kind="speakers", gate_id=decision["gateId"],
                  locale=None, once=f"applied:{item['decisionId']}", verdict="批准",
                  reviewer=item["reviewer"].get("name") or item["reviewer"].get("login"),
                  next=T("按确认的讲员开始翻译和配音", "translation and dubbing start with the confirmed speakers"),
                  url=None)
    log(store, production, "decision.handled", decisionId=item["decisionId"], outcome="applied", receiptSha256=receipt_sha)
    summary.update(receipt=str(receipt_path), receiptSha256=receipt_sha)
    return summary


class Stale(Exception):
    pass


class Failed(Exception):
    pass


def apply_pending(work_root: Path, production: str, *, dry_run: bool = False, send_notice: bool = False) -> list[dict]:
    store = review_gates.Store(work_root)
    results = []
    for item in store.pending(production):
        decision = item["decision"]
        gate_id = decision["gateId"]
        handlers = {"speakers": apply_speakers, "english": apply_english, "track": apply_track, "publish": apply_publish}
        if decision["kind"] not in handlers:
            store.record_outcome(production, gate_id, item["decisionId"], "failed",
                                 message=T("这一步还没有接到播客审核流程", "This step is not connected to the podcast review flow yet"))
            results.append({"decisionId": item["decisionId"], "outcome": "failed", "reason": "unsupported kind"})
            continue
        if decision["kind"] == "english" and decision["verdict"] == "changes_requested":
            store.record_outcome(production, gate_id, item["decisionId"], "applied",
                                 next_stage=T("按退回意见修改英文表后重开这一节", "revise the English table and reopen this step"))
            record = store.production(production)
            record.setdefault("stages", {})[gate_id] = {"state": "changes_requested", "at": review_gates.now_iso()}
            store.write_production(record)
            results.append({"decisionId": item["decisionId"], "outcome": "changes_requested"})
            continue
        try:
            if decision["kind"] == "speakers" and decision["verdict"] == "changes_requested":
                store.record_outcome(production, gate_id, item["decisionId"], "applied",
                                     next_stage=T("按退回意见修改映射后重新打开这一页", "the mapping is revised and the page reopens"))
                record = store.production(production)
                record.setdefault("stages", {})[SPEAKER_GATE] = {"state": "changes_requested", "at": review_gates.now_iso()}
                store.write_production(record)
                record_notice(store, record, "decision.changes_requested", send=send_notice, kind="speakers",
                              gate_id=gate_id, locale=None, once=f"changes:{item['decisionId']}", count=1)
                results.append({"decisionId": item["decisionId"], "outcome": "changes_requested"})
                continue
            result = handlers[decision["kind"]](work_root, production, item, dry_run=dry_run, send_notice=send_notice)
            results.append({"decisionId": item["decisionId"], "outcome": "applied", **result})
        except Stale as exc:
            store.record_outcome(production, gate_id, item["decisionId"], "rejected_stale", message=str(exc))
            record_notice(store, store.production(production), "decision.rejected_stale", send=send_notice, kind="speakers",
                          gate_id=gate_id, locale=None, once=f"stale:{item['decisionId']}",
                          url=page_url(production, gate_id))
            results.append({"decisionId": item["decisionId"], "outcome": "rejected_stale", "reason": str(exc)})
        except (Failed, GateError) as exc:
            store.record_outcome(production, gate_id, item["decisionId"], "failed", message=str(exc))
            record_notice(store, store.production(production), "decision.failed", send=send_notice, kind="speakers",
                          gate_id=gate_id, locale=None, once=f"failed:{item['decisionId']}", reason=str(exc))
            results.append({"decisionId": item["decisionId"], "outcome": "failed", "reason": str(exc)})
    return results


# ---- commands
def cmd_register(args) -> int:
    run = args.run.resolve()
    production = args.production or derive_production(run)
    page = episode_from_page_config(args.page_config.resolve()) if args.page_config else {}
    page = {**page, "sunday": args.sunday or page.get("sunday"), "title": args.title or page.get("title"),
            "speaker": args.speaker or page.get("speaker"), "pageId": args.page_id or page.get("pageId")}
    record = register(args.work_root.resolve(), production, run, segments=args.segments, speaker_map=args.speaker_map,
                      page=page, locales=args.locales.split(",") if args.locales else None,
                      sunday=page.get("sunday"), title=page.get("title"), speaker=page.get("speaker"),
                      page_id=page.get("pageId"), rehearsal=args.rehearsal)
    print(json.dumps({"production": production, "kind": record.get("kind"), "runs": record.get("runs"),
                      "episode": record.get("episode")}, ensure_ascii=False))
    return 0


def cmd_open(args) -> int:
    work = args.work_root.resolve()
    if args.gate == "speakers":
        result = open_speakers(work, args.production, min_share=args.min_share, send_notice=args.notify)
    elif args.gate == "english":
        result = open_english(work, args.production, send_notice=args.notify)
    elif args.gate == "track":
        if not args.locale:
            raise SystemExit("open track needs --locale")
        result = open_track(work, args.production, args.locale, send_notice=args.notify)
    else:
        if not args.intent:
            raise SystemExit("open publish needs --intent <publish-intent.json>")
        result = open_publish(work, args.production, args.intent, send_notice=args.notify)
    print(json.dumps(result, ensure_ascii=False, default=str))
    return 0


def cmd_apply(args) -> int:
    store = review_gates.Store(args.work_root.resolve())
    productions = ([args.production] if args.production else
                   [name for name in store.productions() if (store.production(name) or {}).get("kind") == "podcast"])
    results = [{"production": name, "decisions": apply_pending(args.work_root.resolve(), name, dry_run=args.dry_run,
                                                               send_notice=args.notify)}
               for name in productions]
    print(json.dumps(results, ensure_ascii=False, default=str))
    return 0 if not any(item["outcome"] in ("failed", "rejected_stale") for result in results for item in result["decisions"]) else 1


def cmd_status(args) -> int:
    store = review_gates.Store(args.work_root.resolve())
    names = [args.production] if args.production else store.productions()
    print(json.dumps([{"production": name, "kind": store.production(name).get("kind"), "gates": store.index(name)["gates"]}
                      for name in names], ensure_ascii=False, indent=1, default=str))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--work-root", type=Path, default=ROOT, help="checkout whose artifacts/ holds the production")
    commands = parser.add_subparsers(dest="command", required=True)
    register_cmd = commands.add_parser("register", help="write the production record for a podcast run set")
    register_cmd.add_argument("--production")
    register_cmd.add_argument("--run", type=Path, required=True, help="one locale run, e.g. ...-podcast-zh")
    register_cmd.add_argument("--locales", help="comma separated list (default: setup.json)")
    register_cmd.add_argument("--segments", type=Path)
    register_cmd.add_argument("--speaker-map", type=Path, dest="speaker_map")
    register_cmd.add_argument("--page-config", type=Path)
    register_cmd.add_argument("--sunday")
    register_cmd.add_argument("--title")
    register_cmd.add_argument("--speaker")
    register_cmd.add_argument("--page-id")
    register_cmd.add_argument("--rehearsal", action="store_true")
    register_cmd.set_defaults(func=cmd_register)
    open_cmd = commands.add_parser("open", help="open one review step")
    open_cmd.add_argument("gate", choices=("speakers", "english", "track", "publish"))
    open_cmd.add_argument("--production", required=True)
    open_cmd.add_argument("--min-share", type=float)
    open_cmd.add_argument("--locale")
    open_cmd.add_argument("--intent", type=Path, help="prepared publish intent JSON (publish gate)")
    open_cmd.add_argument("--notify", action="store_true", help="also send the gate.opened notice")
    open_cmd.set_defaults(func=cmd_open)
    apply_cmd = commands.add_parser("apply", help="apply stored decisions (what the review service calls)")
    apply_cmd.add_argument("--production")
    apply_cmd.add_argument("--dry-run", action="store_true")
    apply_cmd.add_argument("--notify", action="store_true", help="also send the decision notices")
    apply_cmd.set_defaults(func=cmd_apply)
    status_cmd = commands.add_parser("status")
    status_cmd.add_argument("--production")
    status_cmd.set_defaults(func=cmd_status)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
