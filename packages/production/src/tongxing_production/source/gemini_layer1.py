"""Single-speaker weekly Layer 1. One immutable Gemini response, no second model.

Timestamps are relative to the uploaded window. Keep the raw word identity
through all edits so an uncertain spelling never becomes a fabricated timing.
"""
from __future__ import annotations

import csv
from decimal import Decimal
from hashlib import file_digest, sha256
from importlib import resources
import json
import math
import operator
from pathlib import Path
import re
import struct
import unicodedata
import wave

from . import english_boundaries as english
from . import gemini_word_edges as edges
from ..storage.files import atomic_json

MODEL = "gemini-transcribe-1"
POLICY = "gemini-verbatim-clauses-v6"
V5_POLICY = "gemini-verbatim-clauses-v5"
DRIFT_POLICIES = (V5_POLICY, POLICY)
MARGIN_POLICIES = ("gemini-verbatim-clauses-v4", *DRIFT_POLICIES)
TIMING_POLICIES = ("gemini-verbatim-clauses-v2", "gemini-verbatim-clauses-v3", *MARGIN_POLICIES)
SAMPLE_RATE = 16000
CHUNK = SAMPLE_RATE // 100  # 10 ms
MAX_UNIT = 12
MAX_EXTENSION_MS = edges.NORMAL_LIMIT_MS
GUARD_MS = edges.GUARD_MS
OPENERS = "\"'“‘([{"
OFFSET = re.compile(r"(\d+(?:\.\d{1,9})?)s")
REPLAY = "gemini-offline-replay-v1"


def file_hash(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def json_hash(data) -> str:
    return sha256(json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                             allow_nan=False).encode()).hexdigest()


def write_json(path: Path, value) -> None:
    atomic_json(path, value)


def _sample(offset: str) -> int:
    match = OFFSET.fullmatch(offset) if isinstance(offset, str) else None
    if not match:
        raise ValueError("missing or invalid word offset")
    return round(Decimal(match[1]) * SAMPLE_RATE)


def _compact(text: str) -> str:
    return "".join(unicodedata.normalize("NFC", text).split())


def _check_repeat(words: list[dict], index: int) -> None:
    """A quarantined repeat is an annotation, never a usable word boundary."""
    if not 0 < index < len(words) - 1:
        raise ValueError("zero-duration repeat cannot be a part or unit edge")
    left, word, right = words[index - 1:index + 2]
    point = word["rawStart"]
    part, suffix = word["wordId"].split("-w")
    position = int(suffix)
    if (word.get("zeroDurationRepeat") is not True
            or left["wordId"] != f"{part}-w{position - 1}" or right["wordId"] != f"{part}-w{position + 1}"
            or not re.fullmatch(r"[A-Za-z]+", word["text"]) or left["text"] != word["text"]
            or (position > 1 and not left["before"].isspace())
            or not word["before"].isspace() or not right["before"].isspace()
            or "originalText" in left or "originalText" in word
            or not left["rawStart"] < left["rawEnd"] == left["end"] == point
            or not point == word["start"] == word["end"] == word["rawEnd"]
            or not point == right["start"] == right["rawStart"] < right["rawEnd"]
            or any(k in word for k in ("onsetCorrection", "tailCorrection", "extendedTail", "releaseMarginMs"))):
        raise ValueError("invalid zero-duration repeat")


def _part_words(text: str, raw_words: list, part: int, previous: int, frames: int) -> list[dict]:
    # Whitespace splitting is not bijective (e.g. two annotations for a numeral).
    # Consume exactly the characters of each annotation, including punctuation.
    content = unicodedata.normalize("NFC", text)
    matches = list(re.finditer(r"\S", content))
    cursor = offset = 0
    words = []
    for index, raw in enumerate(raw_words):
        if not isinstance(raw, dict) or not isinstance(raw.get("word"), str):
            raise ValueError("missing transcription word")
        start, end = _sample(raw.get("startOffset")), _sample(raw.get("endOffset"))
        if not previous <= start <= end <= frames:
            raise ValueError(f"invalid word timing at part {part}, word {index}")
        previous = end
        letters = _compact(raw["word"])
        if not letters or cursor + len(letters) > len(matches):
            raise ValueError(f"word coverage mismatch at part {part}, word {index}")
        first, last = matches[cursor].start(), matches[cursor + len(letters) - 1].end()
        spelling = content[first:last]
        if _compact(spelling) != letters:
            raise ValueError(f"text/word mismatch at part {part}, word {index}")
        leading = content[offset:first]
        if index == 0 and part and not leading:
            leading = " "
        start_ms, end_ms = round(start / SAMPLE_RATE, 3), round(end / SAMPLE_RATE, 3)
        if start != end and start_ms >= end_ms:
            raise ValueError("zero duration at millisecond precision")
        words.append({"wordId": f"p{part}-w{index}", "text": spelling, "before": leading,
                      "start": start_ms, "end": end_ms, "rawStart": start_ms, "rawEnd": end_ms})
        if start == end:
            words[-1]["zeroDurationRepeat"] = True
        cursor += len(letters)
        offset = last
    if not words or cursor != len(matches):
        raise ValueError(f"unmapped text at part {part}")
    for index, word in enumerate(words):
        if word.get("zeroDurationRepeat"):
            _check_repeat(words, index)
            # Reject overlaps, gaps and tiny positive intervals hidden by sample rounding.
            offsets = (raw_words[index - 1]["endOffset"], raw_words[index]["startOffset"],
                       raw_words[index]["endOffset"], raw_words[index + 1]["startOffset"])
            if len({Decimal(value[:-1]) for value in offsets}) != 1:
                raise ValueError("zero-duration repeat requires exactly touching offsets")
    return words


def parse_response(payload: dict, frames: int) -> tuple[str, list[dict]]:
    if (not isinstance(payload, dict) or payload.get("modelVersion") != MODEL
            or not isinstance(payload.get("candidates"), list) or len(payload["candidates"]) != 1):
        raise ValueError("expected one Gemini Transcribe 1 candidate")
    candidate = payload["candidates"][0]
    if not isinstance(candidate, dict) or candidate.get("finishReason") != "STOP":
        raise ValueError("incomplete Gemini transcription")
    parts = (candidate.get("content") or {}).get("parts") or []
    if not parts:
        raise ValueError("empty Gemini transcription")
    texts, words = [], []
    previous = 0
    for part, entry in enumerate(parts):
        if not isinstance(entry, dict) or not isinstance(entry.get("audioTranscription"), dict):
            raise ValueError(f"missing transcription at part {part}")
        transcription = entry["audioTranscription"]
        text = transcription.get("text")
        if not isinstance(text, str) or not text.strip() or not isinstance(transcription.get("words"), list):
            raise ValueError(f"missing audio transcription at part {part}")
        if "text" in entry and (not isinstance(entry["text"], str) or _compact(entry["text"]) != _compact(text)):
            raise ValueError(f"conflicting transcript at part {part}")
        batch = _part_words(text, transcription["words"], part, previous, frames)
        previous = _sample(transcription["words"][-1]["endOffset"])
        texts.append(text.strip())
        words.extend(batch)
    if sum("zeroDurationRepeat" in word for word in words) > 1:
        raise ValueError("multiple zero-duration words require manual timing")
    return " ".join(texts), words


def join_words(words: list[dict]) -> str:
    return "".join(w["before"] + w["text"] for w in words).strip()


def revise_words(unit: dict, replacement: str) -> None:
    """Conservatively accept only unambiguous one-word-for-one-word edits."""
    words = unit["words"]
    if replacement == unit["english"]:
        return
    tokens = list(re.finditer(r"\S+", replacement))
    if (len(tokens) != len(words) or any(not w["before"] for w in words[1:])
            or any(len(w["text"].split()) != 1 for w in words)):
        raise ValueError("edit changes word mapping; manual timing required")
    old = [re.sub(r"[^\w]", "", w["text"].casefold()) for w in words]
    new = [re.sub(r"[^\w]", "", m[0].casefold()) for m in tokens]
    # A deletion and insertion can cancel in the total word count.
    for i, (a, b) in enumerate(zip(old, new)):
        if not b or (a != b and (a in new or b in old or old.count(a) > 1 or new.count(b) > 1)):
            raise ValueError("ambiguous word edit; manual timing required")
    for index, (w, m) in enumerate(zip(words, tokens)):
        if w["text"] != m[0]:
            w.setdefault("originalText", w["text"])
            w["text"] = m[0]
        if index:
            w["before"] = replacement[tokens[index - 1].end():m.start()]
    unit["english"] = join_words(words)
    unit["boundary"]["clauseComplete"] = unit["english"].rstrip(english.CLOSERS).endswith(english.END)


def _audio(wav: Path) -> tuple[int, list[float]]:
    # Stream rather than materializing 8 hours of float PCM. Standard library
    # only: installation of an aligner runtime is optional for this route.
    levels = []
    with wave.open(str(wav), "rb") as stream:
        if (stream.getnchannels(), stream.getsampwidth(), stream.getframerate()) != (1, 2, SAMPLE_RATE):
            raise ValueError("expected mono 16 kHz 16-bit WAV")
        frames = stream.getnframes()
        if not 0 < frames <= SAMPLE_RATE * 8 * 3600:
            raise ValueError("invalid WAV length")
        received = 0
        while block := stream.readframes(CHUNK * 1000):
            received += len(block)
            for row in struct.iter_unpack("<160h", block[:len(block) // 320 * 320]):
                levels.append(math.sqrt(sum(map(operator.mul, row, row)) / CHUNK))
        if received != 2 * frames:
            raise ValueError("truncated WAV")
    return frames, levels


def _level(values: list[float], fraction: float) -> float:
    return sorted(values)[int((len(values) - 1) * fraction)] if values else 0


def _tail(levels: list[float], word: dict, threshold: float, *, at_boundary=False) -> tuple[float, str | None]:
    """Find sustained trailing silence within the last word, protecting weak consonants."""
    start, end = word["start"], word["rawEnd"]
    lo, hi = round(start * 100), round(end * 100)
    if hi - lo < 22:
        return end, None
    clip = levels[lo:hi]
    local = _level(levels[max(lo - 200, 0):hi + 100], .85)
    gate = max(1., min(threshold, local * .35))
    # Reject a noise-only word rather than forcing a minimal word duration.
    if not clip or local < threshold:
        return end, "gemini_weak_tail" if end - start > .5 else None
    original = clip
    peak = max(clip)
    for fallback in ([False, True] if at_boundary else [False]):
        if fallback:
            # A quiet final word may be followed by the next onset just before
            # the nominal boundary. Exclude at most 60 ms, only if the sound
            # continues on the other side. Still require 150 ms of quiet.
            gate = max(1., min(gate, peak * .25))
            if sum(v >= gate for v in levels[hi:hi + 6]) >= 4:
                clip = clip[:-6]
        if peak < gate * 2:
            continue
        last = next((i for i in range(len(clip) - 1, -1, -1) if clip[i] >= gate), -1)
        if last < 0 or len(clip) - last - 1 < 15:
            continue
        proposed = round((lo + last + 1 + 8) / 100, 3)
        if proposed - start < .12 or proposed >= end:
            continue
        reason = "gemini_weak_tail" if fallback else None
        return proposed, "gemini_large_trim" if end - proposed > .30001 else reason
    # A strong onset can extend across the nominal boundary. Only split
    # across a sustained pause, with speech on both sides, and flag the cut.
    if at_boundary and peak >= 2 * threshold:
        cutoff = min(peak * .5, local * .35)
        if sum(v > cutoff for v in levels[hi:hi + 10]) >= 4:
            for j in range(len(original) - 1, max(19, len(original) - 26), -1):
                if max(original[j - 20:j]) > cutoff or original[j] <= cutoff:
                    continue
                last = next((i for i in range(j - 21, -1, -1) if original[i] > cutoff), -1)
                if last >= 3:
                    proposed = round((lo + last + 1 + 8) / 100, 3)
                    return proposed, "gemini_large_trim" if end - proposed > .30001 else "gemini_weak_tail"
    return end, "gemini_weak_tail" if end - start > .9 or peak < gate * 2 else None


_CLAUSE_LEADS = frozenset("""
    and or but yet if even while so when who which because though although whether where whose that
""".split())


def _clause_break(words, start, stop, levels, gate):
    """Allow at most one optional cut. Keep a short coordinated thought intact."""
    span = words[stop-1]["rawEnd"] - words[start]["start"]
    choices = []
    for j in range(start + 3, stop - 2):
        previous, first, second = words[j-1:j+2]
        mark = previous["text"].rstrip(english.CLOSERS)
        if (not first["before"] or not second["before"] or not mark.endswith((",", ";", ":"))
                or re.search(r"\d[,;:]$", mark) or first.get("zeroDurationRepeat")
                or previous.get("zeroDurationRepeat")):
            continue
        head = first["text"].lstrip(OPENERS)
        end, _ = _tail(levels, previous, gate, at_boundary=True)
        quiet = levels[round(end*100):round(first["start"]*100)]
        pause = len(quiet) if sum(x < gate for x in quiet) >= .8 * len(quiet) else 0
        lead = end - words[start]["start"]
        rest = words[stop-1]["rawEnd"] - first["start"]
        subject = (re.fullmatch(r"(i|you|he|she|it|we|they)(['’]\w+)?", head, re.I)
                   or (head.lower() not in _CLAUSE_LEADS and head.istitle() and second["text"].istitle()))
        if subject and pause >= 120 and lead >= .7 and rest >= .5:
            choices.append((2, pause, j, "clause_restart"))
        # Near the cap, prefer a complete lead clause, with enough time on
        # both sides. Do not detach the object of a dangling preposition.
        elif (span >= 10 and lead >= span / 2 and rest >= 2 and head.lower() != "to"
              and mark[:-1].lower() not in ("from", "for", "of", "to", "with", "in", "on")
              and (pause >= 35 or head.lower() in _CLAUSE_LEADS)):
            choices.append((int(pause >= 35), lead, j, "clause_punctuation"))
    return max(choices)[2:] if choices else None


def _cuts(words: list[dict], levels: list[float], gate: float, audio=None) -> list[tuple[int, str]]:
    """Split at eligible punctuation, then split long clauses only with evidence."""
    cuts, start = [], 0
    for i, word in enumerate(words):
        following = words[i + 1] if i + 1 < len(words) else None
        if following and (not following["before"] or not english.closes(word["text"].lstrip(OPENERS), following["text"])):
            continue
        stop = i + 1
        pending = [(start, stop)]
        while pending:
            a, b = pending.pop()
            span = words[b - 1]["rawEnd"] - words[a]["start"]
            # A trailing phoneme can push a 11.9 s clause past the cap.
            # Choose the split on evidence, never truncate the PCM to fit.
            if MAX_UNIT - edges.SHORT_WORD_LIMIT_MS / 1000 < span <= MAX_UNIT and b < len(words):
                preview = words[b - 1].copy()
                _adjust_tail(preview, words[b].copy(), levels, gate, audio)
                span = preview["end"] - words[a]["start"]
            choices = []
            if span > MAX_UNIT:
                fallback = []
                for j in range(a + 2, b - 1):
                    prev = words[j - 1]
                    if (not words[j]["before"] or english.binds_forward(prev["text"].lstrip(OPENERS))
                            or prev.get("zeroDurationRepeat") or words[j].get("zeroDurationRepeat")):
                        continue
                    end, _ = _tail(levels, prev, gate)
                    pause = words[j]["start"] - end
                    marked = prev["text"].rstrip(english.CLOSERS).endswith((",", ":", ";", "—", "–"))
                    if not marked and pause < .15:
                        # Preserve a marked clause if present. Only fall back
                        # to a pause masked by the next onset on long runs.
                        adjusted, _ = _tail(levels, prev, gate, at_boundary=True)
                        pause = words[j]["start"] - adjusted
                        if pause >= .4:
                            balance = min(adjusted - words[a]["start"], words[b-1]["rawEnd"] - words[j]["start"])
                            fallback.append((balance, j, "audible_pause"))
                        continue
                    balance = min(end - words[a]["start"], words[b - 1]["rawEnd"] - words[j]["start"])
                    choices.append((min(.6, pause) + .45 * marked + balance / span, j,
                                    "clause_punctuation" if marked else "audible_pause"))
                if not choices:
                    choices = fallback
            if choices:
                _, cut, basis = max(choices)
                cuts.append((cut, basis))
                pending.extend([(a, cut), (cut, b)])
            elif span <= MAX_UNIT and (a, b) == (start, stop):
                restart = _clause_break(words, a, b, levels, gate)
                if restart:
                    cuts.append(restart)
        cuts.append((stop, "punctuation" if english.closes(word["text"]) else "end_of_audio"))
        start = stop
    return sorted(cuts)


def _continuous_tail(word: dict, next_start: float, levels: list[float], gate: float) -> None:
    """Only use unassigned space when the sound continues across the nominal end."""
    if word["end"] != word["rawEnd"] or next_start - word["end"] < .08:
        return
    boundary = round(word["end"] * 100)
    following = levels[boundary:round(next_start * 100)]
    local = _level(levels[max(0, boundary - 200):boundary + 100], .85)
    threshold = max(8., min(gate, local * .15))
    for frames in (levels[max(0, boundary - 5):boundary], following[:5]):
        if sum(value >= threshold * .8 for value in frames) < 3 or max(frames, default=0) < threshold:
            return
    # Stop at a sustained 40 ms break, never search past a new onset.
    quiet = next((i for i in range(len(following) - 3)
                  if max(following[i:i + 4]) < threshold), len(following))
    upper = min(round(next_start * 1000) - GUARD_MS, round(word["end"] * 1000) + MAX_EXTENSION_MS)
    proposed = min(upper, (boundary + quiet) * 10 + GUARD_MS)
    if proposed > round(word["end"] * 1000):
        word.update(end=proposed / 1000, extendedTail=True)


def _adjust_tail(word: dict, following: dict | None, levels: list[float], gate: float, audio) -> None:
    word["end"], reason = _tail(levels, word, gate, at_boundary=True)
    a, b = round(word["start"] * 100), round(word["rawEnd"] * 100)
    if audio is not None:
        local = _level(levels[max(a-200, 0):b+100], .85)
        edges.refine_end(word, levels, local, gate, audio)
        edges.check_decay(word, levels, local, audio)
        if word["rawEnd"] - word["end"] > .30001:
            reason = "gemini_large_trim"
    if reason and not word.get("tailHint"):
        word["tailHint"] = reason
    if following is not None:
        next_start = following["start"]
        _continuous_tail(word, next_start, levels, gate)
        if audio is not None:
            threshold = max(8., min(gate, _level(levels[max(b-200, 0):b+100], .85) * .15))
            edges.short_release(word, next_start, levels, threshold)
            edges.limit_background(word, next_start, levels, local, audio)
            edges.adjacent_onset(word, following, levels, threshold)
    if audio is not None:
        edges.refine_release(word, levels, local, audio)
        if following is not None:
            edges.recover_consonant(word, following["start"], levels, local, audio)
        # Anchor the voice estimate at the onset. A long trailing pause can
        # otherwise dominate the entire local window.
        onset_level = _level(levels[max(a-200, 0):a+50], .85)
        edges.settle_tail(word, following["start"] if following else word["rawEnd"],
                          levels, onset_level, audio)


def _flag_compression(words: list[dict], stop: int) -> None:
    """Mark dense off-grid runs just before an active gap, without retiming.

    Native offsets in the recorded responses usually lie on a 20 ms grid.
    Interpolated runs can end on-grid. Require multiple short, contiguous
    words and tolerate one regular word at the end of the run.
    """
    start = stop
    irregular = 0
    while start:
        w = words[start-1]
        if start < stop and w["rawEnd"] != words[start]["rawStart"]:
            break
        if any(round(w[k] * 1000) % 20 for k in ("rawStart", "rawEnd")):
            irregular += 1
        elif start != stop:
            break
        start -= 1
    if irregular >= 8 and words[stop-1]["rawEnd"] - words[start]["rawStart"] <= (stop-start) * .20:
        for w in words[start:stop]:
            w["driftHint"] = True


def _units(words: list[dict], levels: list[float], audio=None) -> list[dict]:
    # Level is in signed 16-bit PCM units. Bound adaptive noise by speech level.
    speech = _level(levels, .85)
    gate = max(2., min(speech * .30, max(_level(levels, .20) * 4, speech * .16)))
    previous = 0
    for index, word in enumerate(words):
        current = round(word["start"] * 100)
        if current - previous >= 70 and sum(x > 2 * gate for x in levels[previous:current]) >= 25:
            word["gapHint"] = True
            if current - previous >= 200:
                _flag_compression(words, index)
        previous = round(word["end"] * 100)
    units, start = [], 0
    for stop, basis in _cuts(words, levels, gate, audio):
        group = words[start:stop]
        last = group[-1]
        _adjust_tail(last, words[stop] if stop < len(words) else None, levels, gate, audio)
        text = join_words(group)
        units.append({"sourceUnitId": f"u{len(units) + 1:04d}", "english": text,
                      "sourceWordIds": [w["wordId"] for w in group], "words": group,
                      "start": group[0]["start"], "end": last["end"],
                      "boundary": {"basis": basis, "clauseComplete": text.rstrip(english.CLOSERS).endswith(english.END)}})
        start = stop
    for i, unit in enumerate(units):
        nxt = units[i + 1]["start"] if i + 1 < len(units) else unit["end"]
        unit["boundary"]["pauseAfterSeconds"] = round(nxt - unit["end"], 3)
        first, last = unit["words"][0], unit["words"][-1]
        lo, hi = round(unit["start"] * 100), round(unit["end"] * 100)
        prev = round(units[i - 1]["end"] * 100) if i else 0
        if lo - prev > 3 and sum(x > gate for x in levels[lo - 4:lo]) >= 3:
            first["leadingHint"] = True
        if (lo - prev >= 70 and sum(x > 2 * gate for x in levels[prev:lo]) >= 25):
            # A long gap can also mean compressed offsets in the preceding
            # sentence. Both sides need review. Never stretch words to fill it.
            first["gapHint"] = True
            if i:
                units[i-1]["words"][-1]["gapHint"] = True
        if i == len(units) - 1 and len(levels) - hi >= 70 and sum(x > 2 * gate for x in levels[hi:]) >= 25:
            last["gapHint"] = True
    return units


def _word_ids(counts: list[int]) -> list[str]:
    return [f"p{part}-w{i}" for part, count in enumerate(counts) for i in range(count)]


def validate_manifest(manifest: dict) -> None:
    units = manifest["sourceUnits"]
    meta = manifest["input"]["gemini"]
    if (meta.get("model") != MODEL or meta.get("modelVersion") != MODEL
            or meta["audioSeconds"] != round(meta["audioFrames"] / SAMPLE_RATE, 3)
            or abs(meta["windowEnd"] - meta["windowStart"] - meta["audioFrames"] / SAMPLE_RATE) > .05
            or manifest["policy"]["timingBasis"] != "gemini_native_word_offsets"):
        raise ValueError("invalid Gemini timing identity")
    expected = _word_ids(meta["partWordCounts"])
    dropped = meta.get("droppedWordIds", [])
    omitted = set(dropped)
    if (not units or len(dropped) != len(omitted) or not omitted.issubset(expected)
            or len(expected) != manifest["input"]["words"]):
        raise ValueError("invalid Gemini word coverage")
    ids, previous, previous_raw = [], 0., 0.
    previous_extended = False
    repeat_id = None
    for index, unit in enumerate(units):
        words = unit["words"]
        if not words or unit["sourceUnitId"] != f"u{index + 1:04d}":
            raise ValueError("invalid unit order or empty unit")
        unit_ids = [w["wordId"] for w in words]
        ids.extend(unit_ids)
        if unit_ids != unit["sourceWordIds"] or join_words(words) != unit["english"]:
            raise ValueError("unit text or word identity mismatch")
        if unit["start"] != words[0]["start"] or unit["end"] != words[-1]["end"]:
            raise ValueError("unit/word timing mismatch")
        for position, w in enumerate(words):
            if "zeroDurationRepeat" in w:
                _check_repeat(words, position)
                if (repeat_id is not None or manifest["policy"]["unitPolicy"] != POLICY
                        or manifest.get("status") != "machine_anchor_candidate_requires_review"
                        or manifest.get("releaseEligible") is not False
                        or manifest.get("translationEligible", False) is not False
                        or manifest.get("humanReview", {}).get("humanApproval") is not False
                        or not re.fullmatch(r"[0-9a-f]{64}", str(meta.get("rulesSha256")))):
                    raise ValueError("zero-duration repeat is only allowed in a v6 review candidate")
                repeat_id = w["wordId"]
            elif (not previous <= w["start"] < w["end"] <= meta["audioSeconds"]
                    or not w["start"] < w["rawEnd"] <= meta["audioSeconds"]
                    or not previous_raw <= w["rawStart"] <= w["start"] or not w["text"].strip()):
                raise ValueError("word timing outside source, overlapping or empty")
            onset = w.get("onsetCorrection")
            shift = round((w["start"] - w["rawStart"]) * 1000)
            correction = w.get("tailCorrection")
            if ((onset or correction or "driftHint" in w) and (manifest["policy"]["unitPolicy"] not in TIMING_POLICIES
                    or not re.fullmatch(r"[0-9a-f]{64}", str(meta.get("timingRulesSha256"))))):
                raise ValueError("unbound Gemini timing correction")
            if "driftHint" in w and (w["driftHint"] is not True or manifest["policy"]["unitPolicy"] not in DRIFT_POLICIES):
                raise ValueError("invalid Gemini timing drift hint")
            if "releaseMarginMs" in w and (manifest["policy"]["unitPolicy"] not in MARGIN_POLICIES
                    or w["releaseMarginMs"] not in (10, 40) or w["end"] == w["rawEnd"]
                    or not re.fullmatch(r"[0-9a-f]{64}", str(meta.get("timingRulesSha256")))):
                raise ValueError("invalid release margin")
            if correction is not None:
                if correction == "background":
                    raw_frames = round(w["rawEnd"]*100) - round(w["start"]*100)
                    kept_frames = round(w["end"]*100) - round(w["start"]*100)
                    if (manifest["policy"]["unitPolicy"] not in DRIFT_POLICIES or not 200 <= raw_frames <= 600
                            or kept_frames not in range(18, 79, 10) or "releaseMarginMs" in w):
                        raise ValueError("invalid Gemini background trim")
                elif correction in ("quiet_decay", "unvoiced_gap"):
                    if not w["end"] < w["rawEnd"]:
                        raise ValueError("invalid trimmed word")
                elif correction not in ("shared_pause", "short_release") or w["end"] <= w["rawEnd"]:
                    raise ValueError("invalid Gemini extension reason")
            if onset is not None or shift or w["start"] != w["rawStart"]:
                if (manifest["policy"]["unitPolicy"] not in TIMING_POLICIES
                        or onset not in ("quiet_lead", "shared_pause")
                        or not 395 <= round((w["rawEnd"] - w["rawStart"])*1000) <= 1210
                        or not 150 <= shift <= (360 if onset == "quiet_lead" else 1120)
                        or round((w["rawEnd"] - w["start"]) * 1000) < 80):
                    raise ValueError("invalid Gemini onset correction")
            if previous_extended and round((w["start"] - previous) * 1000) < GUARD_MS:
                raise ValueError("extended tail reaches next word")
            previous_extended = w["end"] > w["rawEnd"]
            limit = MAX_EXTENSION_MS
            if correction == "short_release":
                if (manifest["policy"]["unitPolicy"] not in TIMING_POLICIES or not previous_extended
                        or round((w["rawEnd"] - w["rawStart"]) * 1000) > 240):
                    raise ValueError("invalid short-word release")
                limit = edges.SHORT_WORD_LIMIT_MS
            if (previous_extended != w.get("extendedTail", False)
                    or round((w["end"] - w["rawEnd"]) * 1000) > limit):
                raise ValueError("invalid tail extension")
            previous, previous_raw = w["end"], w["rawEnd"]
        following = units[index + 1]["start"] if index + 1 < len(units) else unit["end"]
        if unit["boundary"]["pauseAfterSeconds"] != round(following - unit["end"], 3):
            raise ValueError("unit pause mismatch")
    if repeat_id != meta.get("zeroDurationRepeatWordId"):
        raise ValueError("missing or changed zero-duration repeat")
    if (ids != [wid for wid in expected if wid not in omitted]
            or manifest["counts"]["sourceWords"] != len(ids) or manifest["counts"]["sourceUnits"] != len(units)):
        raise ValueError("missing, duplicate or reordered Gemini word IDs")


def validate_response_binding(manifest: dict, raw: Path, *, require_timed_words: bool = True) -> str:
    """Check against the response. Only offline analysis and review may allow an untimed repeat."""
    validate_manifest(manifest)
    meta = manifest["input"]["gemini"]
    if file_hash(raw) != meta["responseSha256"]:
        raise ValueError("Gemini raw response changed")
    text, original = parse_response(json.loads(raw.read_bytes()), meta["audioFrames"])
    repeat_id = next((w["wordId"] for w in original if w.get("zeroDurationRepeat")), None)
    if repeat_id != meta.get("zeroDurationRepeatWordId"):
        raise ValueError("Gemini zero-duration repeat does not match original response")
    if repeat_id is not None and require_timed_words is not False:
        raise ValueError("Gemini zero-duration repeat requires manual review and timing")
    if [w["wordId"] for w in original] != _word_ids(meta["partWordCounts"]):
        raise ValueError("Gemini response word counts changed")
    by_id = {w["wordId"]: w for w in original}
    for unit in manifest["sourceUnits"]:
        for word in unit["words"]:
            frozen = by_id[word["wordId"]]
            if (word.get("originalText", word["text"]) != frozen["text"]
                    or any(word[k] != frozen[k] for k in ("rawStart", "rawEnd"))):
                raise ValueError("Gemini original word changed")
    return text


def boundary_hints(manifest: dict) -> dict:
    hints = {}
    for unit in manifest["sourceUnits"]:
        words = unit["words"]
        codes = {w["tailHint"] for w in words if w.get("tailHint")}
        duration = unit["end"] - unit["start"]
        if any(w.get("gapHint") for w in words):
            codes.add("gemini_audio_gap")
        if any(w.get("driftHint") for w in words):
            codes.add("gemini_timing_drift")
        if any(w.get("zeroDurationRepeat") for w in words):
            codes.add("gemini_zero_duration_repeat")
        if words[0].get("leadingHint"):
            codes.add("gemini_leading")
        if any(w.get("extendedTail") for w in words):
            codes.add("gemini_extended_tail")
        if any(w.get("releaseMarginMs") for w in words):
            codes.add("gemini_weak_tail")
        if any(w.get("tailCorrection") == "unvoiced_gap" for w in words):
            codes.add("gemini_breath")
        if any(w.get("tailCorrection") == "background" for w in words):
            codes.add("gemini_background")
        if manifest["policy"]["unitPolicy"] in DRIFT_POLICIES and any(w["rawEnd"] - w["end"] > .30001 for w in words):
            codes.add("gemini_large_trim")
        if any(w.get("onsetCorrection") for w in words):
            codes.add("gemini_shifted_onset")
        if duration > MAX_UNIT:
            codes.add("gemini_long")
        if len(words) >= 5 and len(words) > 5 * duration:
            codes.add("gemini_fast")
        if re.search(r"\b(\w+\s+\w+)[, ]+\1\b", unit["english"], re.I):
            codes.add("gemini_repetition")
        if len(re.findall(r"\b(?:not|no|none|never|nothing|cannot)\b|n['’]t\b", unit["english"], re.I)) >= 2:
            codes.add("gemini_negation")
        if any(re.search(r"\b[A-Z][a-z]+(?:[-'’][A-Z]?[a-z]+)?\s+[A-Z][a-z]+", w["text"] + " " + n["text"])
               for w, n in zip(words[1:], words[2:])):
            codes.add("gemini_name")
        if codes:
            hints[unit["sourceUnitId"]] = sorted(codes)
    return {"schemaVersion": "sermon-l1-boundary-hints-v1", "anchorManifestJsonSha256": json_hash(manifest),
            "source": MODEL, "units": hints}


def build_candidate(*, wav: Path, raw: Path, receipt: Path, out: Path, source_url: str) -> dict:
    """Verify local evidence before deriving the weekly candidate. Never dispatch."""
    info = json.loads(receipt.read_bytes())
    source = info["source"]
    config = info["request"]["audioTranscriptionConfig"]
    replay = info["schemaVersion"] == REPLAY
    if (info["schemaVersion"] not in (REPLAY, "gemini-transcribe-receipt-v1")
            or info["model"] != MODEL or info["modelVersion"] != MODEL
            or config.get("wordTimestamp") is not True or config.get("mode", "VERBATIM") != "VERBATIM"
            or config.get("diarization") or config.get("sourceText")
            or not source["sourceId"] or not source["date"] or not source_url
            or source["sourceUrlHash"] != sha256(source_url.encode()).hexdigest()
            or not re.fullmatch(r"[a-f0-9]{64}", source["mediaSha256"])
            or not re.fullmatch(r"[a-f0-9]{64}", info["requestSha256"])
            or file_hash(wav) != info["audioSha256"] or file_hash(raw) != info["responseSha256"]):
        raise ValueError("invalid Gemini request or source/response binding")
    if (info["request"].get("model") != MODEL or info["request"].get("temperature") != 0
            or (replay and json_hash(info["request"]) != info["requestSha256"])):
        raise ValueError("Gemini model or request configuration mismatch")
    if not replay:
        intent = json.loads(receipt.with_name("gemini.request.json").read_bytes())
        digest = intent.pop("requestSha256")
        if (intent.get("schemaVersion") != "gemini-transcribe-request-v1"
                or digest != json_hash(intent) or digest != info["requestSha256"]
                or any(info.get(k) != v for k, v in intent.items() if k != "schemaVersion")):
            raise ValueError("Gemini receipt does not match frozen request")
    payload = json.loads(raw.read_bytes())
    with wave.open(str(wav), "rb") as stream:
        frames = stream.getnframes()
    duration = source.get("mediaDurationSeconds", source["windowEnd"])
    # The video container and its extracted PCM can differ by a fraction of an audio packet.
    if ((not replay and info["frames"] != frames)
            or not 0 <= source["windowStart"] < source["windowEnd"] <= duration
            or not abs(source["windowEnd"] - source["windowStart"] - frames / SAMPLE_RATE) <= .05):
        raise ValueError("source window does not match the uploaded WAV")
    text, words = parse_response(payload, frames)
    if words[-1]["end"] > source["windowEnd"] - source["windowStart"] + .0005:
        raise ValueError("word timing outside approved window")
    _, levels = _audio(wav)
    with wave.open(str(wav), "rb") as audio:
        units = _units(words, levels, audio)
    if _compact("".join(u["english"] for u in units)) != _compact(text):
        raise ValueError("transcription changed during segmentation")
    meta = {k: info[k] for k in ("model", "modelVersion", "audioSha256", "requestSha256", "responseSha256")}
    repeat_id = next((w["wordId"] for w in words if w.get("zeroDurationRepeat")), None)
    if repeat_id is not None:
        meta["zeroDurationRepeatWordId"] = repeat_id
    package = resources.files(__package__)
    meta.update(receiptSha256=file_hash(receipt), audioFrames=frames, audioSeconds=round(frames / SAMPLE_RATE, 3),
                windowStart=source["windowStart"], windowEnd=source["windowEnd"],
                replay=replay, rulesSha256=file_hash(package / "gemini_layer1.py"),
                punctuationSha256=file_hash(package / "english_boundaries.py"),
                timingRulesSha256=file_hash(package / "gemini_word_edges.py"),
                partWordCounts=[len(p["audioTranscription"]["words"])
                                for p in payload["candidates"][0]["content"]["parts"]])
    manifest = {
        "schemaVersion": "sermon-sentence-anchor-manifest-v2",
        "status": "machine_anchor_candidate_requires_review", "releaseEligible": False,
        "humanReview": {"humanApproval": False, "englishTranscriptCompleteness": "pending",
                        "sentenceAndPauseBoundaries": "pending", "speakerAttribution": "pending"},
        "policy": {"unitPolicy": POLICY, "timingBasis": "gemini_native_word_offsets",
                   "textSource": MODEL, "speakerSource": "single speaker, no diarization",
                   "splitRule": "word punctuation, supported pauses and clauses", "maxUnitSeconds": MAX_UNIT},
        "input": {"source": raw.name, "sourceId": source["sourceId"], "sourceUrl": source_url,
                  "date": source["date"], "mediaSha256": source["mediaSha256"],
                  "mediaDurationSeconds": duration, "words": len(words), "gemini": meta},
        "counts": {"sourceUnits": len(units), "sourceWords": len(words)}, "sourceUnits": units}
    validate_manifest(manifest)
    hints = boundary_hints(manifest)
    summary = {"units": len(units), "words": len(words), "duration": duration, "mediaSha256": source["mediaSha256"],
               "zeroDurationRepeats": int(repeat_id is not None),
               "anchorManifestJsonSha256": json_hash(manifest), "boundaryHints": len(hints["units"]),
               "maxUnitSeconds": round(max(u["end"] - u["start"] for u in units), 3),
               "over12s": sum(u["end"] - u["start"] > MAX_UNIT for u in units),
               "trimmed": sum(w["end"] < w["rawEnd"] for w in words),
               "extended": sum(w["end"] > w["rawEnd"] for w in words), "replay": replay}
    out.mkdir(parents=True, exist_ok=True)
    transcript = (text + "\n").encode()
    transcript_file = receipt.with_name("raw-gemini.txt")
    if transcript_file.exists() and transcript_file.read_bytes() != transcript:
        raise ValueError("existing raw text does not match the response")
    transcript_file.write_bytes(transcript)
    with (out / "english-review.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["id", "sourceUnitId", "start", "end", "english"])
        for i, unit in enumerate(units, 1):
            writer.writerow([f"s{i:04d}", unit["sourceUnitId"], unit["start"], unit["end"], unit["english"]])
    write_json(out / "english-boundaries.json", hints)
    write_json(out / "layer1-summary.json", summary)
    write_json(out / "anchor-manifest.json", manifest)
    return summary
