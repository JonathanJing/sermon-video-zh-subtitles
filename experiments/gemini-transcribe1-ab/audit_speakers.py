"""Offline speaker-change audit. Never dispatch, assign identities or produce a Layer 1 package."""
from __future__ import annotations

import argparse
from collections import Counter
from itertools import permutations
import json
from pathlib import Path

from tongxing_production.source import english_boundaries, gemini_layer1 as layer
from three_way_gemini import tokens


def read_words(raw, seconds):
    """Keep all labels and unusable offsets visible even when v6 rejects the candidate."""
    if raw.get("modelVersion") != layer.MODEL or len(raw.get("candidates", [])) != 1:
        raise ValueError("expected a Gemini Transcribe 1 response")
    candidate, = raw["candidates"]
    if candidate.get("finishReason") != "STOP":
        raise ValueError("incomplete candidate")
    parts = candidate["content"]["parts"]
    words = []
    for part in parts:
        data = part["audioTranscription"]
        label = data.get("speakerLabel")
        if label is not None and (not isinstance(label, str) or not label.strip()):
            raise ValueError("invalid speaker label")
        chunk = data["words"]
        if not chunk or layer._compact(data["text"]) != layer._compact("".join(w["word"] for w in chunk)):
            raise ValueError("part text and timing tokens differ")
        for word in chunk:
            start, end = [layer._sample(word[k]) / layer.SAMPLE_RATE for k in ("startOffset", "endOffset")]
            if not 0 <= start <= end <= seconds:
                raise ValueError("offset outside recording")
            words.append((word["word"], start, end, label))
    if not words:
        raise ValueError("empty response")
    if any(w[3] is None for w in words) and any(w[3] is not None for w in words):
        raise ValueError("partially labelled audio")
    return words


def match_labels(pairs, actual, predicted):
    """Maximum one-to-one agreement on the clip. Extra clusters count as errors."""
    votes = Counter(pairs)
    if not (1 <= len(actual) <= 8 and 1 <= len(predicted) <= 8):
        raise ValueError("outside the 1–8 speaker range")
    left, right = sorted(predicted), sorted(actual)
    right.extend([None] * (len(left) - len(right)))
    candidates = (dict(zip(left, perm)) for perm in permutations(right, len(left)))
    return max(candidates, key=lambda m: sum(votes[a, p] for p, a in m.items()))


def transitions(rows, key="speakerId"):
    """Return every change and the size of the incoming turn in original words."""
    turns = []
    for i, row in enumerate(rows):
        if not turns or row[key] != turns[-1][1]:
            turns.append([i, row[key], 0])
        turns[-1][2] += row["wordCount"]
    return [(i, rows[i]["start"], rows[i-1][key], who, size) for i, who, size in turns[1:]]


def time_hits(reference, predicted, tolerance):
    """Order-preserving one-to-one matching of directed changes. Never reuse a detection."""
    prev = [0] * (1 + len(predicted))
    for _, start, before, after, _ in reference:
        row = [0]
        for j, (t, a, b) in enumerate(predicted):
            hit = (a, b) == (before, after) and abs(t - start) <= tolerance + 1e-9
            row.append(max(row[-1], prev[j+1], prev[j] + int(hit)))
        prev = row
    return prev[-1]


def score(rows, words, *, aligner, key="speakerId"):
    ref, starts = [], []
    for i, row in enumerate(rows):
        starts.append(len(ref))
        ref.extend((token, i) for token in tokens(row["english"]))
        if len(ref) == starts[-1]:
            raise ValueError("empty reference sentence")
    hyp = [(token, i) for i, w in enumerate(words) for token in tokens(w[0])]
    if not ref or not hyp:
        raise ValueError("empty input")
    ops = aligner.opcodes([x[0] for x in ref], [x[0] for x in hyp])
    matches = {}
    distance = 0
    for tag, a, b, c, d in ops:
        if tag == "equal":
            matches.update(zip(range(a, b), range(c, d)))
        else:
            distance += max(b - a, d - c)
    turns = transitions(rows, key)
    punctuation = set()
    comparable = 0
    onset_ms = []
    for i, start, *_ in turns:
        first = matches.get(starts[i])
        if first is not None:
            onset_ms.append(round(1000 * (words[hyp[first][1]][1] - start)))
    for i, *_ in turns:
        edge = matches.get(starts[i]-1)
        if edge is not None:
            comparable += 1
            w = hyp[edge][1]
            if w+1 < len(words) and english_boundaries.closes(words[w][0], words[w+1][0]):
                punctuation.add(i)
    speakers = {x[key] for x in rows}
    labels = {w[3] for w in words if w[3] is not None}
    out = dict(referenceSentences=len(rows), referenceSpeakers=len(speakers), referenceTokens=len(ref),
               hypothesisTokens=len(hyp), alignedTokens=len(matches), editDistance=distance,
               wer=round(distance/len(ref), 6), referenceChanges=len(turns),
               alignedOutgoingEdges=comparable, changesAfterPunctuation=len(punctuation),
               alignedIncomingEdges=len(onset_ms), incomingWithin200ms=sum(abs(t) <= 200 for t in onset_ms),
               zeroTimeWords=sum(a == b for _, a, b, _ in words),
               speakerLabels=len(labels), attribution=None)
    # Evaluate lexical coverage even when the response has no speaker labels.
    # Every reference token is counted. Insertions belong to the overall WER.
    by_speaker = []
    for s in sorted(speakers):
        positions = {i for i, (_, r) in enumerate(ref) if rows[r][key] == s}
        by_speaker.append(dict(reference=len(positions), aligned=len(positions & matches.keys())))
    out["referenceLexicalCoverage"] = by_speaker
    short = [t for t in turns if t[4] <= 3]
    short_words = []
    for i, *_ in short:
        stop = next((starts[t[0]] for t in turns if t[0] > i), len(ref))
        short_words.append(set(range(starts[i], stop)))
    out["shortTurns"] = dict(total=len(short), fullyMatched=sum(t <= matches.keys() for t in short_words),
                             noneMatched=sum(t.isdisjoint(matches) for t in short_words))
    if not labels:
        return out
    if any(w[3] is None for w in words):
        raise ValueError("partially labelled audio")
    pairs = {i: (rows[ref[i][1]][key], words[hyp[j][1]][3]) for i, j in matches.items()}
    mapping = match_labels(pairs.values(), speakers, labels)
    correct = {i for i, (a, b) in pairs.items() if a == mapping[b]}
    agree = {i for i, (_, r) in enumerate(ref) if rows[r]["alternative"] == rows[r]["speakerId"]}
    predicted = [(b[1], mapping[a[3]], mapping[b[3]]) for a, b in zip(words, words[1:]) if a[3] != b[3]]
    stable = [t for t in turns if starts[t[0]] in agree and starts[t[0]]-1 in agree]

    def metrics(changes):
        return dict(total=len(changes), **{f"within{ms}ms": time_hits(changes, predicted, ms/1000)
                                          for ms in (200, 500, 1000)})

    out["attribution"] = dict(
        correctAligned=len(correct), alignedAgreement=round(len(correct)/len(matches), 6) if matches else None,
        allReferenceCorrectShare=round(len(correct)/len(ref), 6),
        consensusReference=len(agree), consensusAligned=len(agree & matches.keys()),
        consensusCorrect=len(agree & correct), predictedChanges=len(predicted), changes=metrics(turns),
        shortIncomingTurns=metrics(short), consensusChanges=metrics(stable),
        shortTurnsMajorityCorrect=sum(2 * len(turn & correct) > len(turn) for turn in short_words),
        byReferenceSpeaker=[dict(reference=sum(rows[r][key] == s for _, r in ref),
                                 aligned=sum(a == s for a, _ in pairs.values()),
                                 correct=sum(pairs[i][0] == s for i in correct)) for s in sorted(speakers)])
    return out


def main():
    from fastwer import Levenshtein

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("reference", type=Path, help="full sentences on the source clock inside the clip")
    ap.add_argument("response", type=Path, help="unmodified Gemini generateContent response")
    ap.add_argument("--seconds", required=True, type=float, help="input audio duration")
    ap.add_argument("--until", type=float, help="end of the scored prefix of an older full response")
    args = ap.parse_args()
    rows = json.loads(args.reference.read_bytes())
    raw = json.loads(args.response.read_bytes())
    words = read_words(raw, args.seconds)
    stop = args.until if args.until is not None else args.seconds
    if not 0 < stop <= args.seconds or not all(0 <= r["start"] < r["end"] <= stop for r in rows):
        ap.error("reference falls outside the requested interval")
    # Score a complete sentence prefix only. Do not charge a truncated last sentence as insertions.
    words = [w for w in words if w[1] < rows[-1]["end"]]
    result = score(rows, words, aligner=Levenshtein)
    result.update(referenceEnd=rows[-1]["end"], differentReferenceSentences=sum(
        r["speakerId"] != r["alternative"] for r in rows))
    if result["speakerLabels"]:
        result["alternateAttribution"] = score(rows, words, aligner=Levenshtein, key="alternative")["attribution"]
    try:
        layer.parse_response(raw, round(args.seconds * layer.SAMPLE_RATE))
        result["v6WordParser"] = "accepted"
    except ValueError as exc:
        result["v6WordParser"] = str(exc)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
