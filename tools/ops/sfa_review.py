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
import sys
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
        if decision["kind"] != "speakers":
            store.record_outcome(production, gate_id, item["decisionId"], "failed",
                                 message=T("这一步还没有接到播客审核流程", "This step is not connected to the podcast review flow yet"))
            results.append({"decisionId": item["decisionId"], "outcome": "failed", "reason": "unsupported kind"})
            continue
        try:
            if decision["verdict"] == "changes_requested":
                store.record_outcome(production, gate_id, item["decisionId"], "applied",
                                     next_stage=T("按退回意见修改映射后重新打开这一页", "the mapping is revised and the page reopens"))
                record = store.production(production)
                record.setdefault("stages", {})[SPEAKER_GATE] = {"state": "changes_requested", "at": review_gates.now_iso()}
                store.write_production(record)
                record_notice(store, record, "decision.changes_requested", send=send_notice, kind="speakers",
                              gate_id=gate_id, locale=None, once=f"changes:{item['decisionId']}", count=1)
                results.append({"decisionId": item["decisionId"], "outcome": "changes_requested"})
                continue
            result = apply_speakers(work_root, production, item, dry_run=dry_run, send_notice=send_notice)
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
    if args.gate != "speakers":
        raise SystemExit(f"unsupported gate {args.gate!r} (this driver connects l1.speakers)")
    print(json.dumps(open_speakers(args.work_root.resolve(), args.production, min_share=args.min_share,
                                   send_notice=args.notify), ensure_ascii=False, default=str))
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
    open_cmd.add_argument("gate", choices=("speakers",))
    open_cmd.add_argument("--production", required=True)
    open_cmd.add_argument("--min-share", type=float)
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
