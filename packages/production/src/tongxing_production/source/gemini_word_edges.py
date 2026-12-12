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


def _quiet_landing(rms, low, local, peak, minimum, hiss, end):
    """Find a sustained loss of voiced energy, allowing sparse noise in the gap."""
    quiet = max(8., min(.20 * local, .28 * peak))
    floor = max(8., min(.11 * local, .18 * peak))
    for j in range(max(7, minimum), min(end - 16, len(rms) - 26, 140)):
        # Require an audible lead-in and a drop in both broad and low bands.
        if (sum(v >= quiet for v in rms[j-7:j]) < 3
                or max(low[max(0, j-16):j]) < (.10 * peak)**2
                or sum(v >= floor**2 for v in low[j:j+36]) > 2
                or sum(v >= quiet for v in rms[j:j+36]) > 7
                or max(rms[j+4:j+33]) > max(.45 * local, .75 * peak)):
            continue
        # Do not strand a resumed vowel or a separate consonant release.
        if any(sum(v > max(quiet, .21 * peak)**2 for v in low[k:k+6]) >= 5
               for k in range(j+36, min(end-4, j+60))):
            continue
        if hiss and any(sum(hiss[k:k+7]) >= 4 for k in range(j, min(j+50, end-4))):
            continue
        if j+8 <= end - (22 if hiss else 12):
            return j + 8
    return None


def _late_release(rms, low, diff, local, hiss, end, raw, syllables):
    """Only recover a narrow, sustained hiss or a continuing voiced syllable."""
    size = len(rms)
    if end < 4 or size-end < 14 or end > 120:
        return None
    if hiss and raw > 24:
        first = next((k for k in range(max(0, end-4), min(end+32, size-10))
                      if sum(hiss[k:k+7]) >= 5), None)
        if first is not None:
            last = first
            while last < size-4 and any(hiss[last:last+5]):
                last += 1
            if (last+2 >= end+10 and last+2 <= size-5 and sum(hiss[first:last]) >= .55 * (last-first)
                    and sum(diff[first:last]) >= 1.8**2 * sum(x*x for x in rms[first:last])
                    and max(rms[first:last]) < local and max(rms[last:last+7]) < .24 * local
                    and (first < end+12 or max(rms[end:first]) < .25 * local)):
                return last+2
    if end >= 60 or end > raw or size-end < 30 or (syllables < 2 and raw > 24):
        return None
    threshold = max(9., .10 * local)
    voiced = [v > threshold and lo > (.45*v)**2 for v, lo in zip(rms, low)]
    if not any(sum(voiced[k:k+6]) >= 5 for k in range(end, min(end+9, size-7))):
        return None
    stop = next((k for k in range(end+5, min(end+56, size-12))
                 if max(rms[k:k+10]) < threshold), None)
    if stop and stop >= end+12 and sum(voiced[end:stop]) >= .6 * (stop-end):
        return stop+4
    return None


def _weak_word_pause(rms, low, diff, local, minimum):
    """A soft vowel followed by air may never reach the global speech gate."""
    if max(rms[:20]) < max(12., .08 * local):
        return None
    for j in range(max(8, minimum), min(len(rms)-13, 70)):
        if (max(low[max(0, j-11):j]) < max(8., .08*local)**2
                or max(rms[j:]) > .32*local or max(rms[j:j+12]) > .18*local
                or max(low[j:]) > min(.10*local, .35*max(rms[:j]))**2
                or sum(low[j:]) > .5**2 * sum(v*v for v in rms[j:])):
            continue
        if any(sum(d > (1.4*v)**2 and v > .055*local for d, v in zip(diff[k:k+6], rms[k:k+6])) >= 4
               for k in range(j, len(rms)-2)):
            continue
        return j+6
    return None


def _room_transition(rms, low, diff):
    """Find a short voiced attack giving way to several seconds of diffuse sound."""
    for j in range(10, 31, 5):
        if sum(low[:j]) <= .48**2 * sum(v*v for v in rms[:j]):
            continue
        for k in range(j, len(rms)-9, 10):
            power = sum(v*v for v in rms[k:k+10])
            if (sum(low[k:k+10]) >= .45**2 * power
                    or not .72**2 * power < sum(diff[k:k+10]) < 1.13**2 * power):
                break
        else:
            return j+8
    return None


def _release_fall(rms, low, diff, local, peak, raw, fricative):
    """Reclaim padding after a measured release, never through a sustained hiss."""
    end = len(rms)
    if fricative:
        high = [x if d > (1.4*x)**2 else 0 for d, x in zip(diff, rms)]
        tail = sorted(high[-35:])
        level = tail[int(.85 * (len(tail)-1))]
        if level > max(10., local * .06):
            stop = next((k+1 for k in range(end-1, max(4, end-18), -1)
                         if high[k] > .55 * level), None)
            if (stop and stop <= end-3 and sum(v > level*.7 for v in high[stop-6:stop]) >= 3
                    and max(rms[stop:]) < level*.93 and max(low[stop:]) < (.36*level)**2):
                return stop+1
    if raw < end and end >= 24 and not fricative:
        threshold = min(.32 * local, .36 * peak)
        stop = next((j+1 for j in range(end-1, 4, -1) if rms[j] >= threshold), None)
        if (stop and end-stop >= 9 and stop > raw and max(diff[stop:]) < (threshold*1.2)**2):
            return stop+4
    return None


def settle_tail(word, next_start, levels, local, audio):
    """Check the remaining tail once, after the short-window detectors.

    Search for a landing in the first 2.1 seconds. Inspect the remaining
    audio before accepting a long trim, including a change in room sound.
    """
    a, b, e = (round(word[k]*100) for k in ("start", "rawEnd", "end"))
    stop = min(len(levels), round(next_start*100), a+210)
    if (local <= 0 or b > len(levels) or b <= a or e-a < 4 or stop-a < 24
            or word.get("tailCorrection") in ("background", "shared_pause")):
        return
    raw, end = b-a, min(e, stop)-a
    rms = levels[a:stop]
    head = sorted(rms[:min(40, raw)])
    peak = head[int(.90 * (len(head)-1))]
    if peak < max(15., .08 * local):
        return
    text = re.sub("[^a-z]", "", word["text"].lower())
    syllables = max(1, len(re.findall("[aeiouy]+", text.removesuffix("e"))))
    low, diff = _bands(audio, a, stop)
    hiss = []
    if re.search(r"(?:[szx]|[csz]e|sh|ch|ge)$", text):
        floor = max(7., min(.065 * local, .12 * peak))
        hiss = [d > (1.43*v)**2 and v >= floor for d, v in zip(diff, rms)]
    target = None
    room = False
    if raw >= 55 and e <= b and end >= 30:
        target = _quiet_landing(rms, low, local, peak, syllables*10, hiss, end)
    if target is None and raw >= 65 and 24 <= end <= 160 and e <= b:
        target = _weak_word_pause(rms[:end], low[:end], diff[:end], local, syllables*10)
    if target is None and 200 < e-a <= 600 and e <= b and syllables == 1 and not hiss:
        room_low, room_diff = _bands(audio, a, e)
        target = _room_transition(levels[a:e], room_low, room_diff)
        room = target is not None
    if target is None and e <= stop:
        target = _late_release(rms, low, diff, local, hiss, end, raw, syllables)
    if target is None and 14 <= e-a <= stop-a and not word.get("releaseMarginMs"):
        target = _release_fall(rms[:end], low[:end], diff[:end], local, peak, raw,
                               re.search(r"(?:[szxf]|[csz]e|sh|ch|th|st|ge)$", text))
    if target is None or target < 10:
        return
    proposed = (a+target)*10
    native = round(word["rawEnd"]*1000)
    if not room and proposed < round(word["end"]*1000) - 300:
        # An isolated 10 ms click can be ignored, a second voiced phrase cannot.
        tail = levels[a+target:e-10]
        if any(min(tail[i:i+10]) > .5*local for i in range(0, len(tail)-9, 5)):
            return
        if any(min(tail[i:i+3]) > .6*local and max(tail[i-12:i-2]) < .1*local
               for i in range(12, len(tail)-2)):
            return
    if proposed > native:
        short = round((word["rawEnd"] - word["rawStart"]) * 1000) <= 240
        # Beyond 300 ms never use the limit as a cut through a syllable.
        limit = SHORT_WORD_LIMIT_MS if short else NORMAL_LIMIT_MS
        proposed = min(proposed, round(next_start*1000)-GUARD_MS, native+limit)
        if proposed < (a+target-6)*10 or proposed <= native:
            return
        if proposed > native + NORMAL_LIMIT_MS and proposed > round(word["end"]*1000):
            # As with short_release, don't claim a longer extension unless
            # there's an additional 150 ms of quiet before the next word.
            landing = rms[target:target+15]
            if len(landing) < 15 or max(landing) >= max(9., .10*local):
                return
    if proposed == round(word["end"]*1000):
        return
    word["end"] = proposed/1000
    for key in ("releaseMarginMs", "extendedTail", "tailCorrection"):
        word.pop(key, None)
    if proposed > native:
        word["extendedTail"] = True
        if proposed > native + NORMAL_LIMIT_MS:
            word["tailCorrection"] = "short_release"
    elif proposed < native:
        word["tailCorrection"] = "quiet_decay"
    if room:
        word["tailHint"] = "gemini_background"
    elif word.get("tailHint") != "gemini_background":
        word["tailHint"] = "gemini_recovered_tail" if target > end else "gemini_weak_tail"
