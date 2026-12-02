"""tools/ops/drive_upload_watch.py: Saturday Drive folder watcher with Bark pushes and a Gmail backup (no network)."""
import datetime as dt
import json
from pathlib import Path
import plistlib
import shutil
import subprocess

import pytest

from tools.ops import drive_upload_watch as watch

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/drive_upload_watch/folder_20261025.html"
TZ = watch.TZ
KEYS = {"bark-iphone": "IPHONEKEY", "bark-mac": "MACKEY"}


def pt(text):
    return dt.datetime.fromisoformat(text).replace(tzinfo=TZ)


def ms(text):
    return int(pt(text).timestamp() * 1000)


def drive_file(file_id, name, created, modified=None, size=900_000_000):
    return watch.DriveFile(id=file_id, name=name, mime="video/mp4", size=size,
                           earliest=pt(created), latest=pt(modified or created))


def encode_ivd(entries):
    """The folder page's escaping: JSON with brackets, quotes and slashes as \\x5b, \\x5d, \\x22, \\/."""
    rows = [[e["id"], [watch.FOLDER_ID], e["name"], "video/mp4", 0, None, 0, 0, 0,
             e["modified"], e["created"], None, None, e["size"]] for e in entries]
    text = json.dumps([rows]).replace("[", "\\x5b").replace("]", "\\x5d").replace('"', "\\x22").replace("/", "\\/")
    return f"<script>window['_DRIVE_ivd'] = '{text}';</script>"


class Clock:
    def __init__(self, start):
        self.now = pt(start)

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += dt.timedelta(seconds=seconds)


class Bark:
    """Records Bark POSTs; `fail` maps an account's key to how many calls fail first."""

    def __init__(self, fail=None):
        self.calls, self.fail = [], dict(fail or {})

    def __call__(self, url, payload):
        self.calls.append((url, payload))
        key = payload["device_key"]
        if self.fail.get(key, 0):
            self.fail[key] -= 1
            raise OSError("network down")
        return {"code": 200, "message": "success"}

    def titles(self, key="IPHONEKEY"):
        return [p["title"] for _, p in self.calls if p["device_key"] == key]


class Email:
    """Records notices sent by email; `results` scripts True/False/Exception outcomes."""

    def __init__(self, results=(True,)):
        self.sent, self.results = [], list(results)

    def __call__(self, message):
        self.sent.append((message.title, message.url))
        outcome = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class FakeSMTP:
    instances = []

    def __init__(self, host, port, timeout=None):
        self.host, self.port, self.timeout = host, port, timeout
        self.logins, self.messages = [], []
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def login(self, user, password):
        self.logins.append((user, password))

    def send_message(self, message):
        self.messages.append(message)


def make(tmp_path, clock, fetch, *, bark=None, keys=KEYS, local=None, mail=None):
    bark = bark or Bark()
    local_calls = []
    notifier = watch.Notifier(dict(keys), post=bark, sleep=lambda s: None,
                              local=local or (lambda m: local_calls.append(m) or True), mail=mail or Email())
    watcher = watch.Watcher(state_path=tmp_path / "state.json", notifier=notifier, fetch=fetch,
                            clock=clock, sleep=clock.sleep, jitter_seconds=0)
    return watcher, bark, local_calls


OLD = drive_file("old", "Saturday_400pm_Live__1080.mp4", "2026-10-24T19:37:03", "2026-10-24T19:46:10")


def test_real_page_fixture_parses_the_2026_10_24_upload():
    files = watch.parse_listing(FIXTURE.read_text(encoding="utf-8"))
    assert [f.name for f in files] == ["Saturday_400pm_Live__1080.mp4"]
    item = files[0]
    assert item.id == "1ha2OzzjtKUKHWn1h0YaDZpVYUSt7CwfO"
    assert item.size == 903_783_961
    assert item.earliest == pt("2026-10-24T19:37:03.321000")
    assert item.latest == pt("2026-10-24T19:46:10.253000")
    assert item.url == "https://drive.google.com/file/d/1ha2OzzjtKUKHWn1h0YaDZpVYUSt7CwfO/view"


def test_encoded_listing_round_trips_and_missing_listing_fails_loudly():
    page = encode_ivd([{"id": "a", "name": "20261101 BROADCAST MESSAGE.mp4", "size": 5,
                        "created": ms("2026-10-31T18:47:54"), "modified": ms("2026-10-31T18:50:01")}])
    [item] = watch.parse_listing(page)
    assert (item.name, item.earliest, item.latest) == (
        "20261101 BROADCAST MESSAGE.mp4", pt("2026-10-31T18:47:54"), pt("2026-10-31T18:50:01"))
    with pytest.raises(watch.ListingError, match="private or the page format changed"):
        watch.parse_listing("<html>Sign in</html>")
    with pytest.raises(watch.ListingError, match="could not be parsed"):
        watch.parse_listing("<script>window['_DRIVE_ivd'] = '\\x5b';</script>")


def test_window_dates_and_daylight_saving():
    sunday = pt("2026-10-25T09:00")
    window = watch.next_window(sunday)
    assert window.start == pt("2026-10-31T18:00") and window.start.utcoffset() == dt.timedelta(hours=-7)
    assert window.week_start == pt("2026-10-25T00:00")
    assert window.prefix == "20261101"
    after_dst = watch.next_window(pt("2026-11-01T09:00"))
    assert after_dst.end == pt("2026-11-07T22:00") and after_dst.end.utcoffset() == dt.timedelta(hours=-8)
    assert watch.next_window(pt("2026-10-31T22:30")).day == dt.date(2026, 11, 7)
    assert watch.window_on(pt("2026-10-31T12:00")).day == dt.date(2026, 10, 31)
    assert watch.window_on(pt("2026-10-30T19:00")) is None


def test_new_file_is_pushed_once_whatever_its_name_and_old_file_stays_silent(tmp_path):
    clock = Clock("2026-10-31T18:00")
    new = drive_file("new", "Saturday_400pm_Live__1080.mp4", "2026-10-31T19:37:03", "2026-10-31T19:46:10")
    fetch = lambda: [OLD, new] if clock.now >= pt("2026-10-31T19:40") else [OLD]
    watcher, bark, local_calls = make(tmp_path, clock, fetch)

    assert watcher.run() == 0
    assert clock.now >= pt("2026-10-31T22:00")
    found_title = "10/31 19:37 · 这周的证道视频到了"
    assert bark.titles() == ["我开始盯了", found_title]
    assert bark.titles("MACKEY") == bark.titles()
    found = [p for _, p in bark.calls if p["title"] == found_title and p["device_key"] == "IPHONEKEY"][0]
    assert found["body"] == ("这周的证道视频到了：Saturday_400pm_Live__1080.mp4\n"
                             "\n"
                             "  · 大小：0.90 GB\n"
                             "  · 上传时间：19:37 PT\n"
                             "  · 文件名里没带 20261101，按上传时间看是这周的\n"
                             "\n"
                             "你打开看过之后告诉我一声就行，我这边不用你做别的。")
    assert (found["level"], found["group"], found["url"]) == (
        "critical", "sermon-upload", "https://drive.google.com/file/d/new/view")
    assert found["volume"] == "0" and "call" not in found  # shows in focus/dnd, never rings
    start = [p for _, p in bark.calls if p["title"] == "我开始盯了"][0]
    assert start["level"] == "passive" and "推送设备：iphone、mac" in start["body"]
    assert local_calls == []  # the Mac's Bark push arrived
    state = json.loads((tmp_path / "state.json").read_text())
    assert set(state["notified"]) == {"new"} and set(state["baseline"]) == {"old"}
    assert state["windows"]["2026-10-31"]["found"] == ["new"]
    events = [json.loads(line)["event"] for line in (tmp_path / "observations.ndjson").read_text().splitlines()]
    assert events == ["found", "window_closed"]


def test_late_start_reports_a_file_uploaded_before_it_started(tmp_path):
    clock = Clock("2026-10-31T20:30")
    new = drive_file("new", "20261101 BROADCAST MESSAGE.mp4", "2026-10-31T18:47:54")
    watcher, bark, _ = make(tmp_path, clock, lambda: [OLD, new])
    watcher.run()
    found = [p["body"] for _, p in bark.calls if p["title"].endswith("这周的证道视频到了")
             and p["device_key"] == "IPHONEKEY"]
    assert found == ["这周的证道视频到了：20261101 BROADCAST MESSAGE.mp4\n"
                     "\n"
                     "  · 大小：0.90 GB\n"
                     "  · 上传时间：18:47 PT\n"
                     "  · 文件名里带 20261101，看着就是这一场\n"
                     "\n"
                     "你打开看过之后告诉我一声就行，我这边不用你做别的。"]


def test_this_weeks_file_uploaded_before_the_window_is_labelled(tmp_path):
    clock = Clock("2026-10-31T18:00")
    early = drive_file("early", "20261101 BROADCAST MESSAGE.mp4", "2026-10-31T17:30")
    watcher, bark, _ = make(tmp_path, clock, lambda: [early])
    watcher.poll(watch.Window(dt.date(2026, 10, 31)))
    body = bark.calls[0][1]["body"]
    assert "  · 文件名里带 20261101，看着就是这一场" in body
    assert "  · 注意：这个文件在我开始盯之前就传上来了" in body


def test_restart_in_the_window_sends_nothing_again(tmp_path):
    new = drive_file("new", "x.mp4", "2026-10-31T19:00")
    clock = Clock("2026-10-31T19:30")
    first, bark, _ = make(tmp_path, clock, lambda: [OLD, new])
    first.poll(watch.Window(dt.date(2026, 10, 31)))
    first.start(watch.Window(dt.date(2026, 10, 31)), first.slot(watch.Window(dt.date(2026, 10, 31))))
    sent = len(bark.calls)
    second, bark2, _ = make(tmp_path, Clock("2026-10-31T21:59:30"), lambda: [OLD, new])
    second.run()
    assert sent == 4 and bark2.calls == []  # no second start, found or summary notice


def test_empty_window_sends_one_summary_and_a_catch_up_run_does_not_repeat_it(tmp_path):
    clock = Clock("2026-10-31T21:55")
    watcher, bark, _ = make(tmp_path, clock, lambda: [OLD])
    watcher.run()
    summary = [p for _, p in bark.calls if p["title"].endswith("到点收工，本周没见新视频")]
    assert len(summary) == 2 and summary[0]["level"] == "active"
    assert summary[0]["title"] == "10/31 22:00 · 到点收工，本周没见新视频"
    assert summary[0]["body"] == ("18:00 到 22:00 一直盯着，没看到新文件。文件夹里现在只有：\n"
                                  "  · Saturday_400pm_Live__1080.mp4\n"
                                  "如果今晚本来就该有文件，可能是还没传完——你顺手看一眼 Drive 就好。"
                                  "下个窗口我照常盯着。")
    again, bark2, _ = make(tmp_path, Clock("2026-10-31T23:10"), lambda: [OLD])
    again.run()
    assert bark2.calls == []


def test_woken_after_the_window_reads_once_then_summarises(tmp_path):
    new = drive_file("new", "x.mp4", "2026-10-31T19:00")
    watcher, bark, _ = make(tmp_path, Clock("2026-10-31T22:40"), lambda: [OLD, new])
    watcher.run()
    assert bark.titles() == ["10/31 19:00 · 这周的证道视频到了"]


def test_outside_the_window_exits_without_reading(tmp_path):
    reads = []
    for start in ("2026-10-30T19:00", "2026-10-31T17:59", "2026-11-01T00:30"):
        watcher, bark, _ = make(tmp_path, Clock(start), lambda: reads.append(1) or [])
        assert watcher.run() == 0
        assert bark.calls == []
    assert reads == []


def test_three_failed_reads_push_one_error_then_one_recovery(tmp_path):
    clock = Clock("2026-10-31T18:00")
    outcomes = iter([watch.ListingError("folder private")] * 5 + [[OLD]] * 10)

    def fetch():
        value = next(outcomes)
        if isinstance(value, Exception):
            raise value
        return value

    watcher, bark, _ = make(tmp_path, clock, fetch)
    window = watch.Window(dt.date(2026, 10, 31))
    for _ in range(8):
        watcher.poll(window)
    titles = bark.titles()
    assert titles == ["10/31 18:00 · 我读不到那个文件夹了", "文件夹又读得到了"]
    error = [p for _, p in bark.calls if p["title"].endswith("我读不到那个文件夹了")][0]
    assert error["body"] == ("连续 3 次读不到 Broadcast Message Files 文件夹，报错原文是：\n"
                             "  folder private\n"
                             "我还在每 60 秒重试，一通就立刻告诉你；如果一直这样，"
                             "大概是文件夹权限或网盘页面变了，那时候需要你看一眼。")
    assert error["level"] == "timeSensitive"


def test_bark_payload_retries_and_key_stays_out_of_the_url(tmp_path):
    bark = Bark(fail={"IPHONEKEY": 2})
    notifier = watch.Notifier(dict(KEYS), post=bark, sleep=lambda s: None, local=lambda m: True, mail=Email())
    results = notifier.send(watch.Message("t", "b", level="timeSensitive", url="https://drive.google.com/x", sound="bell"))
    assert results == {"bark-iphone": True, "bark-mac": True, "email": True}
    assert len([c for c in bark.calls if c[1]["device_key"] == "IPHONEKEY"]) == 3
    url, payload = bark.calls[-1]
    assert url == "https://api.day.app/push" and "KEY" not in url
    assert payload == {"device_key": "MACKEY", "title": "t", "body": "b", "group": "sermon-upload",
                       "level": "timeSensitive", "isArchive": "1", "url": "https://drive.google.com/x",
                       "sound": "bell"}


def test_local_notification_only_when_the_mac_push_did_not_arrive():
    shown = []
    local = lambda m: shown.append(m.title) or True
    failing = watch.Notifier(dict(KEYS), post=Bark(fail={"MACKEY": 9}), sleep=lambda s: None, local=local,
                             mail=Email())
    assert failing.send(watch.Message("a", "b")) == {"bark-iphone": True, "bark-mac": False, "email": True,
                                                     "local": True}
    iphone_only = watch.Notifier({"bark-iphone": "IPHONEKEY"}, post=Bark(), local=local, mail=Email())
    assert iphone_only.send(watch.Message("c", "d"))["local"] is True
    quiet = iphone_only.send(watch.Message("quiet", "d", level="passive"))
    assert "local" not in quiet and "email" not in quiet
    assert shown == ["a", "c"]


def test_undelivered_notice_is_retried_on_the_next_poll(tmp_path):
    new = drive_file("new", "x.mp4", "2026-10-31T19:00")
    bark = Bark(fail={"IPHONEKEY": 3})
    watcher, bark, _ = make(tmp_path, Clock("2026-10-31T19:30"), lambda: [new], bark=bark,
                            keys={"bark-iphone": "IPHONEKEY"}, local=lambda m: False, mail=Email((False,)))
    window = watch.Window(dt.date(2026, 10, 31))
    watcher.poll(window)
    assert watcher.state["notified"] == {}
    watcher.poll(window)
    assert set(watcher.state["notified"]) == {"new"}


def test_unknown_state_version_is_refused(tmp_path):
    path = tmp_path / "state.json"
    path.write_text('{"version": 99}')
    with pytest.raises(SystemExit, match="unsupported state version 99"):
        watch.load_state(path)


def test_email_runs_only_for_noteworthy_messages_and_a_mail_bug_does_not_block():
    email = Email((True,))
    notifier = watch.Notifier(dict(KEYS), post=Bark(), local=lambda m: True, mail=email)
    assert notifier.send(watch.Message("a", "b", level="active"))["email"] is True
    assert notifier.send(watch.Message("quiet", "b", level="passive")) == {"bark-iphone": True, "bark-mac": True}
    assert email.sent == [("a", None)]

    def boom(message):
        raise RuntimeError("smtp bug")

    broken = watch.Notifier(dict(KEYS), post=Bark(), local=lambda m: True, mail=boom)
    assert broken.send(watch.Message("c", "d"))["email"] is False


def test_email_channel_sends_gmail_smtp_and_keeps_secrets_out_of_logs(monkeypatch, capsys):
    monkeypatch.setattr(watch, "email_credentials", lambda: ("me@example.com", "APPPASSWORD", "me@example.com"))
    FakeSMTP.instances = []
    monkeypatch.setattr(watch.smtplib, "SMTP_SSL", FakeSMTP)
    message = watch.Message("12/05 19:37 · 这周的证道视频到了", "x.mp4 · 0.97 GB · 19:19 PT", level="timeSensitive",
                            url="https://drive.google.com/file/d/ID/view")
    assert watch.send_email(message) is True
    client = FakeSMTP.instances[-1]
    assert (client.host, client.port) == ("smtp.gmail.com", 465)
    assert client.logins == [("me@example.com", "APPPASSWORD")]
    mail = client.messages[-1]
    assert (mail["To"], mail["Subject"]) == ("me@example.com", "[证道视频监控] 12/05 19:37 · 这周的证道视频到了")
    assert (mail["Importance"], mail["X-Priority"], mail["X-MSMail-Priority"]) == (
        "high", "1 (Highest)", "High")
    assert mail["X-Bark-Level"] == "timeSensitive"
    body = mail.get_content()
    assert "x.mp4" in body and "https://drive.google.com/file/d/ID/view" in body
    assert "bark-level=" not in body  # the push level rides in a header, not in the text a human reads
    assert "APPPASSWORD" not in body and "me@example.com" not in body
    assert "APPPASSWORD" not in capsys.readouterr().out
    # A routine wrap-up must not look urgent: no importance headers at all.
    assert watch.send_email(watch.Message("12/05 22:00 · 到点收工，本周没见新视频", "…", level="active")) is True
    quiet = FakeSMTP.instances[-1].messages[-1]
    assert (quiet["Importance"], quiet["X-Priority"], quiet["X-MSMail-Priority"]) == (None, None, None)
    assert quiet["X-Bark-Level"] == "active"


def test_email_failure_is_logged_without_the_address_or_password(monkeypatch, capsys):
    class Broken(FakeSMTP):
        def login(self, user, password):
            raise watch.smtplib.SMTPAuthenticationError(535, b"bad credentials")

    monkeypatch.setattr(watch, "email_credentials", lambda: ("me@example.com", "APPPASSWORD", "me@example.com"))
    monkeypatch.setattr(watch.smtplib, "SMTP_SSL", Broken)
    assert watch.send_email(watch.Message("t", "b")) is False
    out = capsys.readouterr().out
    assert "email push failed: SMTPAuthenticationError" in out
    assert "APPPASSWORD" not in out and "me@example.com" not in out


def test_email_channel_is_skipped_when_unconfigured(monkeypatch):
    monkeypatch.setattr(watch, "email_credentials", lambda: None)
    assert watch.send_email(watch.Message("t", "b")) is False


def test_test_push_requires_every_configured_channel(monkeypatch, capsys):
    results = {"bark-iphone": True, "bark-mac": True, "email": True}
    seen = []

    class Stub:
        def __init__(self, keys, **kwargs):
            self.keys = keys

        def send(self, message):
            seen.append(message)
            return dict(results)

    monkeypatch.setattr(watch, "keychain_keys", lambda accounts=watch.BARK_ACCOUNTS: dict(KEYS))
    monkeypatch.setattr(watch, "email_credentials", lambda: ("me@example.com", "pw", "me@example.com"))
    monkeypatch.setattr(watch, "Notifier", Stub)
    assert watch.main(["test-push"]) == 0
    results["email"] = False
    assert watch.main(["test-push"]) == 1
    assert capsys.readouterr().out.count('"email"') == 2
    results["email"] = True
    assert watch.main(["test-push", "--critical"]) == 0
    assert (seen[-1].level, seen[-1].volume) == ("critical", "0")


def test_launch_agent_starts_saturday_1800_awake_with_system_python(tmp_path):
    plist = plistlib.loads(plistlib.dumps(watch.plist_for(tmp_path / "copy.py", tmp_path)))
    assert plist["StartCalendarInterval"] == {"Weekday": 6, "Hour": 18, "Minute": 0}
    assert plist["RunAtLoad"] is True and "KeepAlive" not in plist
    assert plist["ProgramArguments"] == ["/usr/bin/caffeinate", "-i", "/usr/bin/python3", "-I",
                                         str(tmp_path / "copy.py"), "run"]


@pytest.mark.skipif(not Path(watch.SYSTEM_PYTHON).exists() or shutil.which("plutil") is None,
                    reason="macOS system Python and plutil only")
def test_installed_copy_runs_under_system_python_and_plist_lints(tmp_path):
    script = ROOT / "tools/ops/drive_upload_watch.py"
    result = subprocess.run([watch.SYSTEM_PYTHON, "-I", str(script), "--help"], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    plist = tmp_path / "agent.plist"
    plist.write_bytes(plistlib.dumps(watch.plist_for(tmp_path / "copy.py", tmp_path)))
    assert subprocess.run(["plutil", "-lint", str(plist)], capture_output=True).returncode == 0
