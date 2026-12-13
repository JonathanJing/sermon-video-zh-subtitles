"""Generate blinded pairs and reduce machine ratings, never dispatch a model."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import random
import re
import secrets

from context_dedup import ROOT, ORDER, encode, freeze, parse_response, prepare, sha, validate


def read(path):
    return json.loads(path.read_bytes())


def blind(folder, k, jobs):
    """Shuffle left/right per ID. Only the English and two targets go to the reviewer."""
    arms = {}
    rows = jobs[f"{k}A"][0]
    for arm in "AB":
        name = f"{k}{arm}"
        path = folder / f"{name}.response"
        intent = read(folder / f"{name}.intent")
        prompt = jobs[name][1]
        if intent["prompt"] != sha(prompt.encode()):
            raise ValueError("Prompt hash mismatch")
        raw, metrics = parse_response(path, name, prompt, intent["runtime"]["model"])
        if metrics != read(folder / f"{name}.metrics"):
            raise ValueError("Response metrics mismatch")
        arms[arm] = validate(rows, raw)
        freeze(folder / f"{name}.targets", encode(arms[arm]))
    seed = folder / f"{k}.key"
    if not seed.exists():
        freeze(seed, secrets.token_bytes(32))
    order = random.Random(seed.read_bytes())
    left = {}
    lines = []
    for row, a, b in zip(rows, arms["A"], arms["B"], strict=True):
        sid = row["id"]
        left[sid] = order.choice("AB")
        x, y = (a, b) if left[sid] == "A" else (b, a)
        lines.append(encode(dict(id=sid, en=row["english"], L=x["target"], R=y["target"])))
    freeze(folder / f"blind-{k}.jsonl", b"\n".join(lines) + b"\n")
    return arms, left


def decode(arms, left, ratings):
    choices = {}
    different = {a["id"] for a, b in zip(arms["A"], arms["B"], strict=True)
                 if a["target"] != b["target"]}
    for sid, side, reason in ratings:
        if sid in choices or sid not in different or side not in ("L", "R") or not reason.strip():
            raise ValueError("Invalid rating: " + sid)
        choices[sid] = left[sid] if side == "L" else "AB".replace(left[sid], "")
    return choices


def compare(rows, arms, left, reviews):
    first, second = [decode(arms, left, ratings) for ratings in reviews]
    totals = Counter(A=0, B=0, tie=0, split=0, oneOnly=0, identical=0)
    for row, a, b in zip(rows, arms["A"], arms["B"], strict=True):
        x, y = first.get(row["id"]), second.get(row["id"])
        if a["target"] == b["target"]:
            totals["identical"] += 1
        if x == y:
            totals[x or "tie"] += 1
        else:
            totals["split" if x and y else "oneOnly"] += 1
    return dict(totals)


def consensus_reasons(arms, left, reviews):
    """Count a category once only when both reviewers agree on direction and reason type."""
    choices = [decode(arms, left, ratings) for ratings in reviews]
    tags = {"【保真】": "fidelity", "【术语】": "terminology", "【口播】": "speech"}
    labels = [{sid: tags[reason[:4]] for sid, _, reason in ratings} for ratings in reviews]
    counts = {arm: Counter() for arm in "AB"}
    for sid, arm in choices[0].items():
        if choices[1].get(sid) == arm:
            label = labels[0][sid] if labels[0][sid] == labels[1][sid] else "mixed"
            counts[arm][label] += 1
    return counts


def timestamp(path):
    return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(timespec="milliseconds")


def summarize(folder, jobs):
    design = read(folder / "design.json")
    metrics = {name: read(folder / f"{name}.metrics") for name in jobs}
    runtimes = [read(folder / f"{name}.intent")["runtime"] for name in jobs]
    runtime = runtimes[0]
    if any(r != runtime for r in runtimes):
        raise ValueError("Mixed runtimes")
    totals = {}
    votes = {}
    reasons = {arm: Counter() for arm in "AB"}
    hashes = {}
    for k in range(1, len(ORDER) + 1):
        rows = jobs[f"{k}A"][0]
        arms, left = blind(folder, k, jobs)
        reviews = []
        for label in ("review", "second"):
            rating = folder / f"{label}-{k}.tsv"
            text = rating.read_text().splitlines()
            if not text or text[0] != f"reviewed\t{rows[0]['id']}\t{rows[-1]['id']}":
                raise ValueError("Missing review coverage")
            reviews.append([line.split("\t", 2) for line in text[1:] if line])
            hashes[rating.name] = sha(rating.read_bytes())
        votes[k] = compare(rows, arms, left, reviews)
        for arm, counts in consensus_reasons(arms, left, reviews).items():
            reasons[arm].update(counts)
        for path in (folder / f"blind-{k}.jsonl", folder / f"{k}.key"):
            hashes[path.name] = sha(path.read_bytes())
    for arm in "AB":
        runs = [row for name, row in metrics.items() if name.endswith(arm)]
        totals[arm] = {key: round(sum(r[key] for r in runs), 3) for key in
                       ("promptBytes", "inputTokens", "outputTokens", "totalTokens",
                        "cachedInputTokens", "cacheWrite", "seconds", "apiMs")}
        digits = []
        for name, (chunk, _) in jobs.items():
            if name.endswith(arm):
                for src, out in zip(chunk, read(folder / f"{name}.targets"), strict=True):
                    if re.findall(r"\d+", src["english"]) != re.findall(r"\d+", out["target"]):
                        digits.append(src["id"])
        totals[arm]["digitDifferencesForInspection"] = digits
    report = dict(status="completed", humanApproval=False, model=runtime["model"],
                  effort=runtime["effort"], cliVersion=runtime["cliVersion"],
                  design=design, calls=metrics, totals=totals, blindPreferences=votes,
                  consensusReasons=reasons,
                  reviewHashes=hashes, preferenceTotals={key: sum(v[key] for v in votes.values())
                                                       for key in votes[1]})
    outcome = dict(status="completed", exitCode=0, startedAt=timestamp(folder / "1A.intent"),
                   endedAt=timestamp(folder / f"{list(jobs)[-1]}.response"))
    timings = "stage\tstatus\tseconds\n" + "".join(
        f"{name}\tok\t{r['seconds']}\n" for name, r in metrics.items())
    freeze(folder / "timings.tsv", timings.encode())
    for name, obj in (("outcome", outcome), ("summary", report)):
        freeze(folder / f"{name}.json", (json.dumps(obj, indent=2) + "\n").encode())
    print(totals, votes, report["preferenceTotals"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--blind", type=int, choices=range(1, len(ORDER) + 1))
    args = parser.parse_args()
    folder = args.folder.resolve()
    if ROOT / "artifacts" not in folder.parents:
        parser.error("Use the original artifacts directory")
    jobs = prepare(folder)
    if args.blind:
        blind(folder, args.blind, jobs)
    else:
        summarize(folder, jobs)


if __name__ == "__main__":
    main()
