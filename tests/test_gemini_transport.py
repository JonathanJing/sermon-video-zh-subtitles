"""Offline Gemini transport and paid-request recovery. No real keys or network."""
import base64
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import urllib.error
import wave

import pytest

from tongxing_production.source import gemini_transport as tx


class Provider:
    def __init__(self):
        self.calls = []
        self.error = None
        self.cleanup_failure = False
        self.reply = {"modelVersion": tx.MODEL, "candidates": [{"finishReason": "STOP"}],
                      "usageMetadata": {"promptTokenCount": 53678, "candidatesTokenCount": 7798,
                                        "promptTokensDetails": [{"modality": "AUDIO", "tokenCount": 53677},
                                                                {"modality": "TEXT", "tokenCount": 1}]}}

    def __call__(self, method, path, key, *, data=None, headers=None):
        self.calls.append((method, path))
        assert key == "offline-placeholder"
        if method == "GET" and path == tx.MODEL_PATH:
            return {"name": "models/" + tx.MODEL, "version": tx.MODEL, "supportedGenerationMethods": ["generateContent"]}
        if method == "POST" and path == "/upload/v1beta/files":
            audio = data.read()
            assert len(audio) == int(headers["Content-Length"])
            self.file_hash = base64.b64encode(sha256(audio).hexdigest().encode()).decode()
            return {"file": {"name": "files/test", "state": "PROCESSING"}}
        if method == "GET" and path == "/v1beta/files/test":
            return {"state": "ACTIVE", "uri": tx.BASE + path, "sha256Hash": self.file_hash}
        if method == "DELETE" and path == "/v1beta/files/test":
            if self.cleanup_failure:
                raise TimeoutError
            return {}
        assert method == "POST" and path == tx.MODEL_PATH + ":generateContent"
        self.body = json.loads(data)
        if self.error:
            raise self.error
        return self.reply

    @property
    def generations(self):
        return self.calls.count(("POST", tx.MODEL_PATH + ":generateContent"))


@pytest.fixture
def case(tmp_path, monkeypatch):
    fake = Provider()
    monkeypatch.setattr(tx, "_http", fake)
    monkeypatch.setattr(tx.time, "sleep", lambda _: None)
    wav = tmp_path / "sample.wav"
    with wave.open(str(wav), "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        w.writeframes(b"\x00\x00" * 16000)
    env = tmp_path / "env"
    env.write_text("GOOGLE_API_KEY=offline-placeholder\n")
    args = dict(wav=wav, out=tmp_path / "out", budget_dir=tmp_path / "budget", env_file=env,
                source={"sourceId": "sample", "sourceUrlHash": "a" * 64, "mediaSha256": "b" * 64,
                        "date": "2026-11-08", "windowStart": 5, "windowEnd": 6},
                settings=dict(projectAlias="test", credentialVersion="v1", authorizationId="test",
                              uploadAuthorized=True, paidTranscriptionAuthorized=True,
                              weeklyCapUsd=4, perRequestCapUsd=4, customVocabulary=["Tustin", "Irvine", "Tustin"]))
    return fake, args


def test_single_call_shared_cache_and_no_key_on_recovery(case):
    fake, args = case
    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(lambda _: tx.transcribe(**args), range(2))
    assert first == second
    assert fake.generations == 1 and first["cleanup"] == "deleted"
    cfg = {"wordTimestamp": True, "diarization": False, "mode": "VERBATIM", "languageCodes": ["en-US"],
           "customVocabulary": ["Irvine", "Tustin"]}
    assert fake.body["generationConfig"] == {"temperature": 0, "audioTranscriptionConfig": cfg}
    assert list(fake.body["contents"][0]["parts"][0]) == ["fileData"]
    assert first["request"]["audioTranscriptionConfig"] == cfg
    assert first["estimatedCostMicrousd"] == 125583
    assert first["responseSha256"] == sha256((args["out"] / "gemini.raw.json").read_bytes()).hexdigest()
    for artifact in args["out"].parent.rglob("*.json"):
        assert "offline-placeholder" not in artifact.read_text() and "/files/test" not in artifact.read_text()
    args["env_file"].unlink()
    args["out"] = args["out"].parent / "recovery"
    assert tx.transcribe(**args) == first
    assert fake.generations == 1


@pytest.mark.parametrize("setting,value", [
    ("uploadAuthorized", False), ("paidTranscriptionAuthorized", 1), ("authorizationId", ""),
    ("projectAlias", "../invalid"), ("perRequestCapUsd", .15), ("weeklyCapUsd", 1.2),
    ("credentialVersion", ""), ("customVocabulary", [str(i) for i in range(1001)]),
])
def test_preflight_blocks_before_network(case, setting, value):
    fake, args = case
    args["settings"][setting] = value
    with pytest.raises(tx.GeminiError) as err:
        tx.transcribe(**args)
    assert err.value.kind in ("config", "budget") and not fake.calls


def test_source_window_and_request_identity(case):
    fake, args = case
    args["source"]["windowStart"] = 0
    with pytest.raises(tx.GeminiError, match="window"):
        tx.transcribe(**args)
    assert not fake.calls
    args["source"]["windowStart"] = 5
    tx.transcribe(**args)
    args["settings"]["languageCodes"] = []
    with pytest.raises(tx.GeminiError, match="identity"):
        tx.transcribe(**args)
    args["settings"].pop("languageCodes")
    (args["out"] / "gemini.raw.json").write_text("{}")
    with pytest.raises(tx.GeminiError, match="response changed"):
        tx.transcribe(**args)
    assert fake.generations == 1


@pytest.mark.parametrize("error", [TimeoutError("do not disclose"), urllib.error.HTTPError("", 503, "private", {}, None)])
def test_unknown_outcome_blocks_across_weeks_and_projects_are_independent(case, monkeypatch, error):
    fake, args = case
    fake.error = error
    with pytest.raises(tx.GeminiError) as raised:
        tx.transcribe(**args)
    assert raised.value.kind == "unknown_outcome" and "private" not in str(raised.value)
    assert fake.calls[-1][0] == "DELETE"
    monkeypatch.setattr(tx, "_week", lambda: "2027-W01")
    other = {**args, "source": {**args["source"], "sourceId": "other"}, "out": args["out"].parent / "other"}
    fake.error = None
    with pytest.raises(tx.GeminiError, match="reconciliation"):
        tx.transcribe(**other)
    assert fake.generations == 1
    other["settings"] = dict(args["settings"], projectAlias="other")
    other["out"] = args["out"].parent / "third"
    assert tx.transcribe(**other)["model"] == tx.MODEL
    request_id = json.loads((args["out"] / "gemini.request.json").read_text())["requestSha256"]
    tx.reconcile(budget_dir=args["budget_dir"], project_alias="test", request_sha256=request_id, charged=True)
    with pytest.raises(tx.GeminiError, match="previously charged"):
        tx.transcribe(**args)
    assert fake.generations == 2


def test_rejection_releases_budget_and_incomplete_result_cannot_be_rebought(case):
    fake, args = case
    fake.error = urllib.error.HTTPError("", 429, "private", {}, None)
    with pytest.raises(tx.GeminiError, match="429"):
        tx.transcribe(**args)
    fake.error = None
    fake.reply["candidates"][0]["finishReason"] = "MAX_TOKENS"
    for _ in range(2):
        with pytest.raises(tx.GeminiError, match="complete candidate"):
            tx.transcribe(**args)
    assert fake.generations == 2


def test_recovery_after_crash_before_settlement(case, monkeypatch):
    fake, args = case
    fake.cleanup_failure = True
    with monkeypatch.context() as patch:
        def crash(*args):
            raise SystemExit(9)
        patch.setattr(tx, "_finish", crash)
        with pytest.raises(SystemExit):
            tx.transcribe(**args)
    assert tx.transcribe(**args)["cleanup"] == "expiry_pending"
    assert fake.generations == 1


def test_missing_usage_retains_full_reservation_until_reconciled(case):
    fake, args = case
    fake.reply.pop("usageMetadata")
    result = tx.transcribe(**args)
    assert result["estimatedCostMicrousd"] is None
    other = {**args, "source": {**args["source"], "sourceId": "other"}, "out": args["out"].parent / "other"}
    with pytest.raises(tx.GeminiError, match="reconciliation"):
        tx.transcribe(**other)
    tx.reconcile(budget_dir=args["budget_dir"], project_alias="test", request_sha256=result["requestSha256"], charged=True)
    with pytest.raises(tx.GeminiError, match="cap exceeded"):
        tx.transcribe(**other)
    assert tx.transcribe(**args) == result and fake.generations == 1


@pytest.mark.parametrize("target", ["cache", "request", "receipt", "ledger"])
def test_unreadable_evidence_never_triggers_replacement(case, target):
    fake, args = case
    receipt = tx.transcribe(**args)
    folder = args["budget_dir"] / "google" / "test"
    paths = {"cache": folder / (receipt["requestSha256"] + ".json"),
             "ledger": folder / "ledger.json", "receipt": args["out"] / "gemini.receipt.json",
             "request": args["out"] / "gemini.request.json"}
    paths[target].write_bytes(b'{"truncated"')
    with pytest.raises(tx.GeminiError) as exc:
        tx.transcribe(**args)
    assert exc.value.kind == "identity" and fake.generations == 1


def test_explicit_no_charge_releases_exact_request(case):
    fake, args = case
    fake.error = TimeoutError()
    with pytest.raises(tx.GeminiError):
        tx.transcribe(**args)
    request = json.loads((args["out"] / "gemini.request.json").read_text())
    request_id = request.pop("requestSha256")
    assert tx._digest(request) == request_id
    with pytest.raises(tx.GeminiError):
        tx.reconcile(budget_dir=args["budget_dir"], project_alias="test", request_sha256="0" * 64, charged=False)
    tx.reconcile(budget_dir=args["budget_dir"], project_alias="test", request_sha256=request_id, charged=False)
    fake.error = None
    assert tx.transcribe(**args)["requestSha256"] == request_id and fake.generations == 2


def test_failed_upload_validation_cleans_remote_without_paid_dispatch(case, monkeypatch):
    fake, args = case

    def invalid_upload(method, path, key, **kwargs):
        reply = fake(method, path, key, **kwargs)
        if path == "/v1beta/files/test" and method == "GET":
            reply["sha256Hash"] = "wrong"
        return reply

    monkeypatch.setattr(tx, "_http", invalid_upload)
    with pytest.raises(tx.GeminiError, match="upload identity"):
        tx.transcribe(**args)
    assert fake.calls[-1][0] == "DELETE" and not fake.generations


def test_no_implicit_ambient_key(case, monkeypatch):
    fake, args = case
    monkeypatch.setenv("GOOGLE_API_KEY", "ambient")
    args["env_file"].write_text("OTHER_FIELD=none\n")
    with pytest.raises(tx.GeminiError, match="GOOGLE_API_KEY"):
        tx.transcribe(**args)
    assert not fake.calls
