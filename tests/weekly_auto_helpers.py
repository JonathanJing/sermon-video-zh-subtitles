"""Synthetic Layer 1 inputs for the weekly-auto tests: no recording, no sermon text, no network."""
import hashlib
import json
from pathlib import Path
import re
import wave


def install_voice(monkeypatch, folder: Path, backend: str = "mlx") -> Path:
    """Register only this test's synthetic conversion. Kickoff still reads and hashes the file."""
    import tts_identity

    checkpoint = folder / ("checkpoint-75d28-mlx8bit" if backend == "mlx" else "checkpoint-75d28")
    checkpoint.mkdir(parents=True, exist_ok=True)
    (checkpoint / "model.safetensors").write_bytes(f"{backend}-weights".encode())
    if backend == "mlx":
        source = tts_identity.source_sha_for_speaker("eric_pilot")
        monkeypatch.setitem(tts_identity.MLX_8BIT_SHA256, source, hashlib.sha256(b"mlx-weights").hexdigest())
        (checkpoint / "config.json").write_text(json.dumps({
            "quantization": {"bits": 8, "group_size": 64, "mode": "affine"},
            "talker_config": {"spk_id": {"eric_pilot": 3000}},
        }))
    return checkpoint


# What a review page shows that is not the driver's own wording, so it has no English twin: names and
# titles, the sermon's text, references, what a reviewer typed, and notes a model wrote.
CONTENT = {"title", "titles", "series", "speaker", "name", "english", "target", "spoken", "before", "after", "note", "asked", "did",
           "scripture", "displayRef", "unparsed", "value", "chapters", "books", "attribution", "category", "badge", "source",
           "concept", "primarySubject", "anchorTerm", "quote", "draftedQuote", "rejected", "why", "fileName", "login", "tags",
           "default"}                                         # the value a field offers: the same titles and references again
_CJK = re.compile(r"[\u4e00-\u9fff]")


def missing_english(value, path="", allowed=frozenset()) -> list[str]:
    """Every Chinese text a page reads must have its English beside it (<key>En), except CONTENT and `allowed` paths."""
    found = []
    if isinstance(value, dict):
        for key, item in value.items():
            here = f"{path}.{key}" if path else key
            if key in CONTENT or key.endswith("En") or here in allowed:
                continue
            texts = [item] if isinstance(item, str) else [x for x in item if isinstance(x, str)] if isinstance(item, list) else []
            if any(_CJK.search(text) for text in texts) and not value.get(f"{key}En"):
                found.append(f"{here}: {texts[0]}")
            found += missing_english(item, here, allowed)
    elif isinstance(value, list):
        for item in value:
            found += missing_english(item, f"{path}[]", allowed)
    return found

SENTENCES = [
    "Good evening, everyone, and welcome.",
    "We are continuing our series in chapter 21.",
    "The writer says the city had 12 gates.",
    "And I want you to notice who is at the center.",
    "It is not the walls.",
    "It means your ordinary work is not wasted.",
    "Let's pray.",
]


def make_raw(sentences=SENTENCES, start=1.0):
    """A whisper-1 verbose_json answer: one segment per sentence, 0.3 s words, 0.6 s between sentences."""
    words, segments, t = [], [], start
    for sentence in sentences:
        first = t
        for token in sentence.split():
            words.append({"word": token.strip(".,?!"), "start": round(t, 2), "end": round(t + 0.3, 2)})
            t += 0.4
        segments.append({"start": round(first, 2), "end": round(t - 0.1, 2), "text": " " + sentence})
        t += 0.5
    return {"duration": round(t + 1.0, 2), "text": " ".join(sentences), "segments": segments, "words": words}


# How the other recognizer heard u0004: the base text and this reading disagree in that one sentence.
HEARD_DIFFERENTLY = [s.replace("who is at the center", "who's at the center of it all") for s in SENTENCES]


def write_text_pass(layer1: Path, text: str, duration: float, model: str = "gpt-transcribe"):
    """The text pass as l1_transcribe.py leaves it: one chunk, the raw text, the usage."""
    layer1.mkdir(parents=True, exist_ok=True)
    chunks = [{"chunk": 0, "start": 0.0, "end": duration, "model": model, "reference": "raw-cohere.json",
               "referenceWords": len(text.split()), "words": len(text.split()),
               "attempts": [{"attempt": 1, "words": len(text.split()), "seconds": 0.1}], "text": text}]
    (layer1 / "gpt-transcribe-chunks.json").write_text(json.dumps(chunks), encoding="utf-8")
    (layer1 / "raw-gpt-transcribe.txt").write_text(text + "\n", encoding="utf-8")
    usage_path = layer1 / "transcribe-usage.json"
    usage = json.loads(usage_path.read_text()) if usage_path.exists() else {"models": {}}
    usage["models"][model] = {"audioSeconds": duration, "calls": 1}
    usage_path.write_text(json.dumps(usage))


def write_transcript(layer1: Path, sentences=SENTENCES, second_pass=None):
    """The files of the timing-pass route (whisper-1 words and text), with a text pass that differs in one sentence."""
    raw = make_raw(sentences)
    layer1.mkdir(parents=True, exist_ok=True)
    (layer1 / "raw-whisper.json").write_text(json.dumps(raw), encoding="utf-8")
    words = [{"text": w["word"], "start": w["start"], "end": w["end"]} for w in raw["words"]]
    (layer1 / "words.json").write_text(json.dumps(words), encoding="utf-8")
    text = second_pass or " ".join(sentences).replace("who is at the center", "who's at the center of it all")
    write_text_pass(layer1, text, raw["duration"])
    usage = json.loads((layer1 / "transcribe-usage.json").read_text())
    usage["models"]["whisper-1"] = {"audioSeconds": raw["duration"], "calls": 1}
    (layer1 / "transcribe-usage.json").write_text(json.dumps(usage))
    return raw


def write_cohere(raw_path: Path, words_path: Path, sentences=HEARD_DIFFERENTLY):
    """What l1_cohere.py leaves: the local recognizer's words, segments and reading."""
    raw = make_raw(sentences)
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    raw_path.write_text(json.dumps({"schemaVersion": "sermon-cohere-timing-v1", "text": raw["text"], "words": raw["words"],
                                    "segments": raw["segments"], "model": {"modelId": "CohereLabs/cohere-transcribe-2.0"}}),
                        encoding="utf-8")
    words_path.write_text(json.dumps([{"text": w["word"], "start": w["start"], "end": w["end"]} for w in raw["words"]]),
                          encoding="utf-8")
    return raw


def fake_align(raw: dict, shift: dict | None = None) -> dict:
    """A forced aligner for tests: a text base keeps its placed words; a table's text is spread over each unit,
    a unit holding one of `shift`'s words starting that many seconds later."""
    words = []
    if raw.get("words"):
        words = [{"word": w["word"], "start": w["start"], "end": w["end"]} for w in raw["words"]]
    else:
        for segment in raw["segments"]:
            tokens = segment["text"].split()
            start = segment["start"] + max([value for key, value in (shift or {}).items() if key in tokens] or [0.0])
            step = (segment["end"] - start) / len(tokens)
            words += [{"word": t, "start": round(start + i * step, 3), "end": round(start + (i + 1) * step - 0.01, 3)}
                      for i, t in enumerate(tokens)]
    return {**raw, "words": words, "timingQuality": "test_forced_alignment", "alignment": {"aligner": "test", "seamsResolved": []}}


def write_wav(path: Path, seconds: float, rate: int = 16000):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(b"\x00\x00" * int(seconds * rate))
