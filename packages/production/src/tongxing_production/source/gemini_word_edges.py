"""Deterministic refinements at English phrase breaks on the original PCM.

All indices here are 10 ms frames. A word owns its original timestamps forever.
A changed effective end, or a moved onset, must carry a reason for listening.
"""
from __future__ import annotations

import operator
import struct
import wave

NORMAL_LIMIT_MS = 300
SHORT_WORD_LIMIT_MS = 600
GUARD_MS = 40


def _bands(audio: wave.Wave_read, begin: int, end: int) -> tuple[list[float], list[float]]:
    """Low-band and first-difference mean square, only near a proposed end."""
    audio.setpos(begin * 160)
    samples = audio.readframes((end - begin) * 160)
    if len(samples) != (end - begin) * 320:
        raise ValueError("missing boundary audio")
    low, diff = [], []
    for block in struct.iter_unpack("<160h", samples):
        # Mean over eight samples suppresses upper-band energy. The first
        # difference distinguishes strong sibilants from flatter breath noise.
        low.append(sum(sum(block[i:i+8]) ** 2 for i in range(0, 160, 8)) / (20 * 64))
        energy = sum(map(operator.mul, block, block))
        cross = sum(map(operator.mul, block, block[1:]))
        diff.append((2 * (energy - cross) - block[0]**2 - block[-1]**2) / 159)
    return low, diff


def _air_break(clip, low, diff, quiet, local, gate, effective):
    """Look for a fall, then sustained unvoiced noise without a new vowel.

    Keep 90 ms after the fall. Leave the last 40 ms out of the spectrum
    because the next onset may start just before its nominal timestamp.
    """
    size = len(clip)
    for j in range(max(8, size - 60), min(effective - 12, size - 18) + 1):
        peak = max(clip[max(0, j - 30):j])
        valley = clip[j:j+4]
        if peak < max(gate * .65, local * .23) or sum(valley) / 4 > min(peak * .35, local * .21):
            continue
        tail = clip[j:-4]
        if (not 1.4 * max(valley) <= max(tail) <= min(peak * 1.05, local * .82)
                or sum(tail) > .62 * peak * len(tail) or sum(v > quiet for v in tail) < 8):
            continue
        power = sum(v * v for v in tail)
        if (sum(low[j:-4]) > .32**2 * power
                or not .78**2 * power < sum(diff[j:-4]) < 1.36**2 * power
                or sum(v > quiet and lo > (.4 * v)**2 for v, lo in zip(tail, low[j:-4])) >= 3):
            continue
        return j + 9
    return None


def refine_end(word, levels, local, gate, audio):
    """Recover quiet final words missed by a global gate, then check for breath."""
    a, b = (round(word[k] * 100) for k in ("start", "rawEnd"))
    end = round(word["end"] * 100)
    if b > len(levels) or b - a < 21 or end - a < 16:
        return
    # Work backwards from the unambiguous silence, never through later speech.
    # Allow a short pickup at the next onset or a separate breath after >=250 ms.
    quiet = max(4., min(gate * .5, local * .12, max(levels[a:min(b, a+25)]) * .30))
    for margin, minimum in ((0, 12), (6, 22), (25, 50)):
        pos = b - margin
        if pos - a < 12:
            continue
        cut = next((j + 1 for j in range(pos - 1, a - 1, -1) if levels[j] >= quiet), a)
        if (cut - a < 6 or b - cut < minimum
                or cut + 8 > end - 4 or max(levels[a:cut]) < quiet * 2):
            continue
        if margin == 6 and max(levels[b-6:b]) >= quiet and sum(v >= quiet for v in levels[b:b+6]) < 4:
            continue
        if margin == 25:
            pickup = levels[b-25:b-5]
            if (max(pickup) > local * .5 or sum(v > quiet for v in pickup) < 5
                    or max(levels[b-5:b]) > local * .5):
                continue
            low, _ = _bands(audio, b-25, b-5)
            if sum(low) > .32**2 * sum(v*v for v in pickup):
                continue
        word.update(end=(cut + 8) / 100, tailCorrection="quiet_decay")
        return
    # No full quiet interval. Use spectral evidence only on the final 900 ms.
    first = max(a, b - 90)
    if end - first < 20:
        return
    low, diff = _bands(audio, first, b)
    proposed = _air_break(levels[first:b], low, diff, quiet, local, gate, end-first)
    if proposed is not None:
        word.update(end=(first + proposed) / 100, tailCorrection="unvoiced_gap")


def short_release(word, next_start, levels, threshold):
    """Bridge one brief closure in a short word only if sound also ends in the gap."""
    raw = word["rawEnd"]
    b, c = round(raw * 100), round(next_start * 100)
    added = round((word["end"] - raw) * 1000)
    if (round((raw - word["rawStart"]) * 1000) > 240 or added not in (0, NORMAL_LIMIT_MS)
            or c-b < 20 or b < 1 or max(levels[max(0, b-8):b]) < threshold * 2):
        return
    gap = levels[b:min(c, b+75)]
    resume = next((j for j in range(11) if min(gap[j:j+6]) > threshold), None)
    if resume is None or max(gap[resume:resume+12]) < threshold * 1.5:
        return
    stop = next((j for j in range(resume+6, min(len(gap)-3, 57)) if max(gap[j:j+4]) < threshold), None)
    if stop is None:
        return
    # Beyond the normal cap require sustained energy, then 150 ms of
    # quiet with at most two low-level spikes. Avoid a mid-syllable cut.
    if stop + 4 > NORMAL_LIMIT_MS // 10:
        landing = gap[stop:stop+15]
        if (len(landing) < 15 or sum(v >= threshold for v in landing) > 2
                or max(landing) > 1.5 * threshold or min(gap[max(10, resume):stop-3]) < threshold * .75):
            return
    end_ms = min(round(next_start * 1000) - GUARD_MS, (b + stop + 4) * 10,
                 round(raw * 1000) + SHORT_WORD_LIMIT_MS)
    if end_ms > round(word["end"] * 1000):
        word.update(end=end_ms/1000, extendedTail=True, tailCorrection="short_release")


def adjacent_onset(word, following, levels, threshold):
    """Resolve a shared offset only across a clear pause inside the next word."""
    b = round(word["rawEnd"] * 100)
    c = round(following["rawEnd"] * 100)
    if word["rawEnd"] != following["rawStart"] or not 40 <= c-b <= 120 or b < 5:
        return
    head = levels[b:c]
    if word["end"] == word["rawEnd"] and min(levels[b-5:b+15]) > threshold * 1.5:
        pause = next((j for j in range(15, min(26, len(head)-25)) if max(head[j:j+20]) < threshold), None)
        if pause is None:
            return
        onset = next((j for j in range(pause+20, len(head)-4) if min(head[j:j+5]) > threshold * 1.5), None)
        if onset is not None:
            word.update(end=(b+pause+4)/100, extendedTail=True, tailCorrection="shared_pause")
            following.update(start=(b+onset-4)/100, onsetCorrection="shared_pause")
    elif max(head[:5]) <= threshold:
        # A weak lead-in is not evidence of a late onset. Require both a
        # quiet interval and sustained strong attack inside the same word.
        onset = next((j for j in range(20, min(40, len(head)-5))
                      if max(head[j-5:j]) < 1.2 * threshold and min(head[j:j+5]) > 2.5 * threshold
                      and max(head[:j]) < 2.5 * threshold), None)
        if onset is not None:
            following.update(start=(b+onset-4)/100, onsetCorrection="quiet_lead")
