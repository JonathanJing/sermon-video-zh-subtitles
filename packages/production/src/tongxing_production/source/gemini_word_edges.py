"""Deterministic refinements at English phrase breaks on the original PCM.

All indices here are 10 ms frames. A word owns its original timestamps forever.
A changed effective end, or a moved onset, must carry a reason for listening.
"""
from __future__ import annotations

import operator
import re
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


def _pause_before_pickup(clip, following, quiet, local, audio, offset):
    """A final noisy pickup can mask a real pause just inside the word."""
    # A short consonant closure alone is insufficient. Require at least 200 ms
    # of quiet, followed by low-level noise or a brief pickup at the next onset.
    size = len(clip)
    continues = sum(v >= quiet for v in following) >= 3
    for j in range(size - 1, max(24, size - 20), -1):
        if clip[j] < quiet or max(clip[j-20:j]) >= quiet:
            continue
        cut = next((k + 1 for k in range(j-21, -1, -1) if clip[k] >= quiet), 0)
        if cut < 8 or max(clip[:cut]) < max(2 * quiet, local * .35):
            continue
        if (continues and size - j <= 8
                and all(max(clip[k:k+4]) >= quiet for k in range(j, size - 3))):
            return cut + 8, "quiet_decay"
        # Preserve isolated releases, unless the pickup is demonstrably
        # low-level broadband noise after a long pause.
        if (size-j >= 4 and j-cut >= 25 and max(clip[j:]) <= local * .45
                and sum(v >= quiet for v in clip[j:]) >= 4):
            low, diff = _bands(audio, offset+j, offset+size)
            power = sum(v*v for v in clip[j:])
            if sum(low) < .5**2 * power and .78**2 * power < sum(diff) < 1.32**2 * power:
                return cut + 8, "unvoiced_gap"
    return None, "quiet_decay"


def _breath_after_voice(clip, low, diff, local, effective):
    """Detect a soft unvoiced interval after a sharp drop in voiced energy."""
    # Ignore only the last 60 ms for pickup. A vowel within the proposed
    # breath, or a high-frequency sibilant, vetoes the cut.
    for j in range(12, min(effective - 12, len(clip) - 18) + 1):
        peak = max(clip[max(0, j-25):j])
        if (peak < local * .6 or max(clip[j:j+3]) > peak * (.35 if len(clip) - j >= 60 else .28)
                or max(low[max(0, j-15):j]) < (.38 * peak)**2):
            continue
        tail = clip[j:-6]
        power = sum(v*v for v in tail)
        if (not (.08 * local)**2 * len(tail) < power < (.65 * peak)**2 * len(tail)
                or max(tail) > min(peak, local * (1.4 if len(tail) >= 100 else 1.1))
                or sum(low[j:-6]) > .55**2 * power
                or not .78**2 * power < sum(diff[j:-6]) < 1.32**2 * power):
            continue
        if any(sum(low[k:k+6]) > (.56**2 * sum(v*v for v in clip[k:k+6]))
               and min(clip[k:k+6]) > .2 * local for k in range(j, len(clip)-11)):
            continue
        # A strong returning syllable can be hidden by surrounding breath.
        if len(tail) >= 35 and any(
                min(clip[k:k+6]) > .5 * local and sum(low[k:k+6]) > .4**2 * sum(v*v for v in clip[k:k+6])
                for k in range(j, len(clip)-11)):
            continue
        # A word can end in a hiss after a weaker syllable. The average
        # spectrum can look like breath even when the last phoneme is clear.
        if any(min(clip[k:k+4]) > .1 * local
               and sum(diff[k:k+4]) > 1.4**2 * sum(v*v for v in clip[k:k+4])
               for k in range(j+6, len(clip)-5)):
            continue
        return j + 8
    return None


def _soft_decay(clip, local, following):
    """Recover a weak final syllable before a sustained low noise floor."""
    if len(clip) < 50:
        return None
    # Allow a pickup that continues into the next word, or isolated noise.
    stop = len(clip)
    if sum(v > .1 * local for v in following[:6]) >= 3:
        # Trace the pickup back from the boundary. An isolated consonant
        # before a new attack belongs to this word, even near the boundary.
        joined = clip[-15:] + following[:2]
        for i in range(14, -1, -1):
            if max(joined[i:i+3]) < local * .08:
                break
            stop -= 1
    peak = max(clip[:min(25, stop)])
    threshold = max(9., min(local * .16, peak * .4))
    if peak < 2 * threshold:
        return None
    end = next((i + 1 for i in range(stop - 1, 0, -1)
                if min(clip[i-1:i+1]) >= threshold), None)
    if (end is not None and stop - end >= 30 and sum(v >= threshold for v in clip[end:stop]) <= 2
            and max(clip[end:stop]) < 2.5 * threshold):
        return max(12, end + 8)
    return None


def _steady_background(clip, low, diff, local, start):
    """After a strong voice, require at least a second of stable broadband sound."""
    powers = []
    for j in range(start, len(clip)-9, 10):
        power = sum(v*v for v in clip[j:j+10])
        if (sum(low[j:j+10]) > .45**2 * power
                or not .72**2 * power < sum(diff[j:j+10]) < 1.1**2 * power):
            return False
        powers.append(power)
    # The level can fall as the room quiets. Require a stable first second
    # and veto renewed loudness or a change of spectrum anywhere after it.
    first = powers[:10]
    if (len(first) < 10 or min(first) < 10 * (.2 * local)**2
            or max(powers) > 4 * min(first)):
        return False
    prior = max(sum(v*v for v in clip[j:j+10]) for j in range(start-10, max(-1, start-40), -10))
    return (prior >= 1.5**2 * sum(first)/len(first)
            and max(low[:start]) >= .5**2 * prior / 10)


def limit_background(word, next_start, levels, local, audio):
    """A continuous background can saturate the normal extension cap."""
    if round((word["end"] - word["rawEnd"]) * 1000) != NORMAL_LIMIT_MS:
        return
    b = round(word["rawEnd"] * 100)
    a = max(b-40, round(word["start"] * 100))
    stop = min(len(levels), round(next_start * 100), b + 125)
    if stop - b < 60:
        return
    low, diff = _bands(audio, a, stop)
    if b-a >= 20 and _steady_background(levels[a:stop], low, diff, local, b-a):
        word.update(end=word["rawEnd"], tailHint="gemini_background")
        word.pop("extendedTail")
        word.pop("tailCorrection", None)
        return
    if next_start - word["rawEnd"] > 3:
        return
    cut = _breath_after_voice(levels[a:stop], low, diff, local, round(word["end"] * 100) - a)
    if cut and (a + cut) / 100 > word["rawEnd"]:
        word.update(end=(a + cut) / 100, tailHint="gemini_breath")


def refine_release(word, levels, local, audio):
    """Shorten padding only after a measured hiss or clean stop before a new onset."""
    a, b = (round(word[k] * 100) for k in ("start", "end"))
    if b - a < 12 or b > len(levels) or word.get("tailCorrection") in ("shared_pause", "unvoiced_gap", "background"):
        return
    start = max(a, b - 25)
    clip = levels[start:b]
    peak = max(clip)
    if peak < max(25., local * .08):
        return
    threshold = max(8., min(local * .15, peak * .3))
    cut = next((i+1 for i in range(len(clip)-1, 0, -1) if clip[i] >= threshold), 0)
    if cut < 6 or not 2 <= len(clip)-cut <= 12:
        return
    _, diff = _bands(audio, start+cut-6, start+cut)
    tail = clip[cut-6:cut]
    hiss = (re.search(r"(?:[szxf]|[csz]e|sh|ch|th)\W*$", word["text"], re.I)
            and sum(diff) >= 1.38**2 * sum(x*x for x in tail) and min(tail) >= .5 * threshold)
    # For a complete stop before a strong new onset keep 40 ms. Otherwise
    # only shorten after a confirmed hiss, keeping one frame of low energy.
    stopped = (b == round(word["rawEnd"] * 100) and len(clip)-cut >= 9
               and max(tail) > 3 * threshold and max(clip[cut:]) < threshold
               and sum(v > 2 * threshold for v in levels[b:b+6]) >= 3)
    if not (hiss or stopped):
        return
    margin = 1 if hiss else 4
    proposed = (start + cut + margin) / 100
    if (word["end"] > word["rawEnd"] and proposed <= word["rawEnd"]) or proposed <= word["start"] + .08:
        return
    word.update(end=proposed, releaseMarginMs=margin * 10)
    if proposed < word["rawEnd"]:
        word["tailCorrection"] = "quiet_decay"


def recover_consonant(word, next_start, levels, local, audio):
    """Recover a stranded final consonant after a short closure.

    Require compatible spelling, sustained high-frequency energy and a
    quiet landing before the next word. Search from the effective end so
    a premature trim inside the native word can also be reversed.
    """
    short = round((word["rawEnd"] - word["rawStart"]) * 1000) <= 240
    if (not (re.search(r"(?:[szx]|[csz]e|sh|ch|[st]ion)\W*$", word["text"], re.I)
             or short and re.search(r"t\W*$", word["text"], re.I))
            or word.get("tailCorrection") in ("shared_pause", "background") or local <= 0):
        return
    end, raw = (round(word[k] * 100) for k in ("end", "rawEnd"))
    stop = min(round(next_start * 100), end + 75, len(levels))
    if stop-end < 20:
        return
    clip = levels[end:stop]
    gate = max(8., local * .05)
    low, diff = _bands(audio, end, stop)
    # A lower-frequency /sh/ can lead directly into a voiced syllable.
    if (word["end"] == word["rawEnd"] and re.search(r"(?:ch|[st]ion)\W*$", word["text"], re.I)
            and min(clip[:12]) > gate*3 and sum(low[:12]) < .32**2 * sum(x*x for x in clip[:12])
            and sum(diff[:12]) > 1.1**2 * sum(x*x for x in clip[:12])):
        # Follow the release to a measured fall, or the next onset if it
        # directly abuts the noise. Never claim more than the normal limit.
        fall = next((j for j in range(12, min(len(clip)-3, 30))
                     if max(clip[j:j+4]) < .3 * max(clip[:j])), len(clip))
        if fall <= 30:
            target = min((end+fall+2)*10, round(next_start*1000)-GUARD_MS,
                         round(word["rawEnd"]*1000)+NORMAL_LIMIT_MS)
            word.update(end=target/1000, extendedTail=True, tailHint="gemini_consonant")
        return
    hiss = [x >= gate and lo < (.32*x)**2 and hi > (1.35*x)**2 for x, lo, hi in zip(clip, low, diff)]
    start = next((i for i in range(13) if sum(hiss[i:i+6]) >= 5), None)
    if start is None or (start > 6 and min(clip[:start]) >= gate):
        return
    last = next((i for i in range(start+6, len(clip)-9)
                 if max(clip[i:i+6]) < gate and max(clip[i:i+10]) < 2.5*gate), None)
    if (last is None or last < 8 or sum(hiss[start:last]) < .5 * (last-start)
            or max(clip[start:last]) < gate * 2 or max(clip[start:last]) > local * 1.5):
        return
    # A separate burst near a discarded boundary may be a new word.
    if raw-end >= 10 and end+start >= raw-4:
        word["tailHint"] = "gemini_uncertain_release"
        return
    limit = SHORT_WORD_LIMIT_MS if short else NORMAL_LIMIT_MS
    target = min((end+last+1)*10, round(word["rawEnd"]*1000) + limit)
    if target > round(word["rawEnd"]*1000) + NORMAL_LIMIT_MS:
        landing = clip[last:last+15]
        if len(landing) < 15 or max(landing) >= gate * 1.5 or sum(v >= gate for v in landing) > 2:
            return
    if (target <= round(word["end"]*1000) or target < (end+last-5)*10
            or target > round(next_start*1000)-GUARD_MS):
        return
    word.update(end=target/1000, tailHint="gemini_consonant")
    word.pop("releaseMarginMs", None)
    word.pop("tailCorrection", None)
    if word["end"] > word["rawEnd"]:
        word["extendedTail"] = True
        if target > round(word["rawEnd"]*1000) + NORMAL_LIMIT_MS:
            word["tailCorrection"] = "short_release"
    elif word["end"] < word["rawEnd"]:
        word["tailCorrection"] = "quiet_decay"


def _fading_voice(clip, low, diff, local, effective):
    """Look for a voice-to-air transition even when the raw tail contains a pickup."""
    stop = min(effective, len(clip)-6)
    for j in range(8, min(75, stop-15)):
        peak = max(clip[max(0, j-25):j])
        if (peak < .12 * local or max(clip[j:j+4]) > .25 * peak
                or max(low[max(0, j-15):j]) < (.42 * peak)**2):
            continue
        tail = clip[j:stop]
        power = sum(v*v for v in tail)
        if (max(tail) > min(peak * .6, local * .35)
                or sum(low[j:stop]) > .4**2 * power
                or not .80**2 * power < sum(diff[j:stop]) < 1.27**2 * power
                or sum(v > local * .04 for v in tail) < 10):
            continue
        if any(max(clip[k:k+4]) > .1*local and (
                sum(low[k:k+4]) > .5**2 * sum(v*v for v in clip[k:k+4])
                or sum(diff[k:k+4]) > 1.35**2 * sum(v*v for v in clip[k:k+4]))
                for k in range(j, stop-3)):
            continue
        return j+8
    return None


def check_decay(word, levels, local, audio):
    """Only check the residual tail after the ordinary word-level trims."""
    a, b, e = (round(word[k]*100) for k in ("start", "rawEnd", "end"))
    if b > len(levels) or local <= 0 or e > b:
        return
    if 200 <= e-a <= b-a <= 600:
        clip = levels[a:e]
        low, diff = _bands(audio, a, e)
        for start in range(10, 71, 10):
            if _steady_background(clip, low, diff, local, start):
                # Nasals can continue under the noise. Do not infer a
                # multi-second cut unless the ending suggests a stop.
                if re.search(r"[bdgkpt]\W*$", word["text"], re.I) and not re.search(r"ng\W*$", word["text"], re.I):
                    word.update(end=(a+start+8)/100, tailCorrection="background")
                else:
                    word["tailHint"] = "gemini_background"
                return
    if not 40 <= b-a <= 250 or e-a < 34 or word.get("tailCorrection") == "unvoiced_gap":
        return
    clip = levels[a:b]
    low, diff = _bands(audio, a, b)
    # Do not ignore a final isolated burst as if it were a pickup.
    if e == b and max(clip[-6:]) > .12 * local and sum(v > .12 * local for v in levels[b:b+6]) < 3:
        return
    cut = _fading_voice(clip, low, diff, local, e-a)
    if cut is not None:
        word.update(end=(a+cut)/100, tailCorrection="unvoiced_gap")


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
    cut, reason = _pause_before_pickup(levels[a:b], levels[b:b+6], quiet, local, audio, a)
    if cut is None and end == b:
        cut = _soft_decay(levels[a:b], local, levels[b:b+10])
    if cut is not None and a + cut < end:
        word.update(end=(a + cut) / 100, tailCorrection=reason)
        return
    # Preserve the short-window detector. For a long pause, look for
    # continuous unvoiced energy all the way to the next pickup.
    first = max(a, b - 90)
    if end - first < 20 or local <= 0:
        return
    low, diff = _bands(audio, first, b)
    proposed = _air_break(levels[first:b], low, diff, quiet, local, gate, end-first)
    # Do not recut a short remnant (e.g. a stop consonant after a vowel).
    if (end == b or end-a >= 60) and (proposed is None or 180 < b-a <= 400):
        start = max(a, b-400)
        if start != first:
            low, diff = _bands(audio, start, b)
        breath = _breath_after_voice(levels[start:b], low, diff, local, end-start)
        if breath is not None:
            first, proposed = start, breath
    if proposed is not None:
        word.update(end=(first + proposed) / 100, tailCorrection="unvoiced_gap")


def short_release(word, next_start, levels, threshold):
    """Bridge a brief closure only if the release also ends in the gap."""
    raw = word["rawEnd"]
    b, c = round(raw * 100), round(next_start * 100)
    added = round((word["end"] - raw) * 1000)
    if added not in (0, NORMAL_LIMIT_MS) or c-b < 20 or b < 2 or max(levels[max(0, b-8):b]) < threshold * 2:
        return
    if round((raw - word["rawStart"]) * 1000) > 240:
        # A brief closure before a final release can straddle the raw offset.
        # Require a strong, isolated burst and a sustained return to silence.
        if (added or b < 5 or c-b < 50 or max(levels[b-5:b]) > threshold
                or min(levels[b+1:b+9]) <= threshold * 1.5):
            return
        stop = next((i for i in range(10, 27) if max(levels[b+i:b+i+20]) < threshold), None)
        if stop:
            end = min((b+stop+4)/100, round(raw + NORMAL_LIMIT_MS/1000, 3))
            word.update(end=end, extendedTail=True)
        return
    gap = levels[b:min(c, b+75)]
    resume = next((j for j in range(11) if min(gap[j:j+6]) > threshold), None)
    if resume is None and min(gap[:3]) > .75 * threshold and min(levels[b-2:b]) > threshold:
        resume = 0
    if resume is None or max(gap[resume:resume+12]) < threshold * 1.5:
        return
    stop = next((j for j in range(resume+6, min(len(gap)-3, 57)) if max(gap[j:j+4]) < threshold), None)
    if stop is None:
        return
    # Beyond the normal cap require sustained energy, then 150 ms of
    # quiet with at most two low-level spikes. Avoid a mid-syllable cut.
    if stop > NORMAL_LIMIT_MS // 10:
        landing = gap[stop:stop+15]
        if (len(landing) < 15 or sum(v >= threshold for v in landing) > 2
                or max(landing) > 1.5 * threshold or min(gap[max(10, resume):stop-3]) < threshold * .75):
            return
    end_ms = min(round(next_start * 1000) - GUARD_MS, (b + stop + 4) * 10,
                 round(raw * 1000) + (SHORT_WORD_LIMIT_MS if stop > NORMAL_LIMIT_MS // 10 else NORMAL_LIMIT_MS))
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
