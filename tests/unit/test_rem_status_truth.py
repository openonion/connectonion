"""Status says what is true: mailbox age, a stuck round, the last known Codex week. Fictional data."""
from datetime import timedelta

import pytest

from connectonion.rem import quota, service
from connectonion.rem.config import read_config, set_config
from connectonion.rem.files import state_path, write_json
from tests.unit.test_rem_collection_failure import mixed_sources, notebook  # noqa: F401


def _gmail(root):
    return service.mailbox_state("gmail", service.subscriptions(root)["gmail"], root=root)


@pytest.mark.parametrize("count", [1, 66])
def test_background_failure_streak_is_counted_and_said_in_status_and_today(tmp_path, rem_clock, count):
    from rich.text import Text
    from connectonion.cli.commands.rem_status import _today
    from connectonion.rem.config import prepare
    from connectonion.rem.reader import snapshot
    prepare(tmp_path)
    set_config(tmp_path, ["schedule.timezone", "UTC"])
    start = service.now() - timedelta(days=2)
    for index in range(count + 1):
        stamp = (start + timedelta(minutes=30 * index)).isoformat()
        turn = {"turn_id": str(index), "started_at": stamp, "finished_at": stamp,
                "result": "failed" if index else "completed", "reason": "Permission denied: /outside/.git"}
        write_json(state_path(tmp_path, f"turns/{index:03}.json"), turn)
    write_json(state_path(tmp_path, "last-turn.json"), turn)
    value = service.status(tmp_path)
    warning = value["schedule_failure"]
    assert warning["failures"] == count
    assert warning["since"] == (start + timedelta(minutes=30)).isoformat()
    output = Text.from_markup("\n".join(_today(tmp_path, value))).plain
    noun = "turn failed" if count == 1 else "turns failed"
    assert f"Background: the last {count} {noun}, since " in output
    assert warning["since"][:16].replace("T", " ") in output
    assert " UTC" in output
    assert "Last error: Permission denied: /outside/.git" in output
    assert "co rem logs" in output
    assert snapshot(tmp_path, today=True)["status"]["schedule_failure"] == warning


@pytest.mark.parametrize("last", ["completed", "running", "skipped"])
def test_background_failure_streak_stops_after_success_or_while_starting(tmp_path, rem_clock, last):
    write_json(state_path(tmp_path, "turns/first.json"), {
        "started_at": "2026-09-06T00:00:00Z", "result": "failed", "reason": "fixture"})
    write_json(state_path(tmp_path, "last-turn.json"), {"started_at": "2026-09-07T00:00:00Z", "result": last})
    assert service.schedule_failure(tmp_path) is None


@pytest.mark.parametrize("count,language", [(1, "en"), (66, "en"), (66, "zh")])
def test_reader_today_background_status_says_failure_count_and_since(count, language):
    import json
    import re
    from connectonion.rem.reader import TEMPLATE
    from tests.unit.test_rem_reader import _run_reader_js
    function = re.search(r"function turnTrouble\(.*?\n\}", TEMPLATE.read_text(), re.S)[0]
    script = f'uiLanguage = {json.dumps(language)}; const REM = {{status: {{timezone: "Australia/Sydney"}}}};\n' + function
    script += '\nconsole.log(JSON.stringify(turnTrouble(' + json.dumps({
        "code": "blocked", "failures": count, "since": "2026-11-14T14:00:00+00:00",
        "evidence": "Permission denied: /private/fixture/.git"}) + ')));'
    output = _run_reader_js(script)
    # #3156: local time in the reader's words (14:00 UTC is 01:00 on the 15th in Sydney), never ISO or UTC.
    assert str(count) in output and "01:00" in output and "15" in output
    assert "UTC" not in output and "2026-11-14" not in output
    assert ("failed" if language == "en" else "失败") in output
    assert "/private/fixture" not in output


@pytest.mark.parametrize("empty,language,said", [
    (3, "en", "the last 3 turns ran but produced nothing"), (1, "en", "the last 3 turns failed (1 ran but produced nothing)"),
    (3, "zh", "最近 3 轮运行了但没有产出"), (1, "zh", "最近 3 轮失败（其中 1 轮运行了但没有产出）")])
def test_reader_today_says_how_many_turns_ran_but_produced_nothing(empty, language, said):
    import json
    import re
    from connectonion.rem.reader import TEMPLATE
    from tests.unit.test_rem_reader import _run_reader_js
    function = re.search(r"function turnTrouble\(.*?\n\}", TEMPLATE.read_text(), re.S)[0]
    script = f'uiLanguage = {json.dumps(language)};\n' + function
    script += '\nconsole.log(JSON.stringify(turnTrouble(' + json.dumps({
        "code": "repeated_failure", "failures": 3, "empty": empty, "since": "2026-11-14T14:00:00+00:00",
        "evidence": "The turn produced nothing: co rem next passed its deadline 3 times"}) + ')));'
    assert said in _run_reader_js(script)


def test_a_mailbox_last_read_more_than_a_day_ago_is_not_a_tick(mixed_sources):
    root = mixed_sources[0]
    write_json(state_path(root, "source_reads.json"), {"gmail": {
        "at": (service.now() - timedelta(hours=34)).isoformat(), "error": ""}})
    state, fix = _gmail(root)
    assert state == "last read 34 hours ago" and fix  # a fix means ✗, not ✓
    write_json(state_path(root, "source_reads.json"), {"gmail": {
        "at": (service.now() - timedelta(hours=2)).isoformat(), "error": ""}})
    assert _gmail(root) == ("read by the daily round", "")


def test_a_failed_read_says_when_the_last_good_one_was(mixed_sources, monkeypatch):
    root = mixed_sources[0]
    service._record_source_read(root, "gmail")
    later = service.now() + timedelta(hours=30)
    monkeypatch.setattr(service, "now", lambda: later)
    service._record_source_read(root, "gmail", "Gmail read failed: RemError")
    state, fix = _gmail(root)
    assert state.startswith("last read failed") and state.endswith("; last good read 30 hours ago") and fix


def _round(root, slot):
    write_json(state_path(root, "round.json"), {"phase": "daily-update", "slot": slot.isoformat(),
                                                "started_at": slot.isoformat(), "pending": "native-fixture"})


def test_a_round_still_pending_after_later_slots_is_stuck_with_its_reason(tmp_path, rem_clock):
    from connectonion.rem.config import prepare
    prepare(tmp_path)
    set_config(tmp_path, ["schedule.times", "01:00,04:00", "schedule.timezone", "UTC"])
    moment = service.now()
    _round(tmp_path, moment.replace(hour=1, minute=0) - timedelta(days=1))
    write_json(state_path(tmp_path, "last-turn.json"), {"result": "failed", "reason": "Codex quota exhausted",
                                                        "started_at": moment.isoformat()})
    stuck = service.round_state(tmp_path, read_config(tmp_path))
    assert stuck["state"] == "stuck" and stuck["reason"] == "Codex quota exhausted"
    assert service.status(tmp_path)["round"] == stuck
    _round(tmp_path, service.latest_slot(read_config(tmp_path), moment))
    assert service.round_state(tmp_path, read_config(tmp_path))["state"] == "working"
    write_json(state_path(tmp_path, "round.json"), {"done": True})
    assert service.round_state(tmp_path, read_config(tmp_path)) is None


def test_an_unreadable_codex_week_uses_the_last_recorded_reading(tmp_path, rem_clock, monkeypatch):
    from connectonion.rem.config import prepare
    prepare(tmp_path)
    future = int((service.now() + timedelta(days=3)).timestamp())
    reading = {"used_percent": 93, "window_minutes": 10080, "resets_at": future, "plan": "pro"}
    write_json(state_path(tmp_path, "runs/run_week.json"), {"id": "run_week", "phase": "daily-update",
               "started_at": service.now().isoformat(), "quota": {"before": reading}})
    config = {**read_config(tmp_path), "runner": "codex"}
    unknown = {"unknown": "app-server exited"}
    monkeypatch.setattr(quota, "read", lambda config, request=None: unknown)
    found = quota.meter(tmp_path, config)
    assert found["used_percent"] == 93 and found["last_recorded"] == "app-server exited"
    assert "93%" in quota.floor_block(found, config["limits"])
    # A reading from a week that has reset tells nothing about this one.
    write_json(state_path(tmp_path, "runs/run_week.json"), {"id": "run_week", "phase": "daily-update",
               "started_at": service.now().isoformat(), "quota": {"before": {**reading, "resets_at": 1}}})
    assert quota.meter(tmp_path, config) == unknown


@pytest.mark.parametrize("hours,text", [(34, "34 hours"), (50, "2 days"), (1, "1 hour")])
def test_ages_read_as_hours_then_days(hours, text):
    assert service.age(timedelta(hours=hours)) == text


def test_each_night_is_measured_once_and_status_shows_it(tmp_path, monkeypatch):
    import json
    from datetime import datetime, timezone
    from connectonion.rem import night_stats
    from connectonion.rem.config import prepare
    prepare(tmp_path)
    set_config(tmp_path, ["schedule.timezone", "UTC", "schedule.profile", "dense"])
    monkeypatch.setattr(service, "now", lambda: datetime(2026, 11, 9, 13, tzinfo=timezone.utc))
    def at(hour, day=8):
        return datetime(2026, 11, day, hour, tzinfo=timezone.utc).isoformat()
    for name, start, end in (("a", at(23), at(1, 9)), ("b", at(3, 9), at(4, 9)), ("c", at(18), at(19))):
        write_json(state_path(tmp_path, f"turns/{name}.json"), {"started_at": start, "finished_at": end, "result": "completed"})
    runs = [("r1", "daily-update", "investigate", "completed", "native-1", 0), ("r2", "daily-update", "investigate", "parked", "native-2", 0),
            ("r3", "daily-update", "investigate", "refused", "native-3", 0), ("r4", "reply-draft", "reply-draft", "completed", "native-4", 0),
            ("r5", "sync", "maintain", "completed", "native-5", 12)]
    for name, phase, stage, outcome, task, items in runs:
        write_json(state_path(tmp_path, f"runs/run_{name}.json"), {"id": name, "phase": phase, "stage": stage, "outcome": outcome,
                   "task_id": task, "items": items, "started_at": at(2, 9)})
    [row] = night_stats.record(tmp_path)
    assert row == {"night": "2026-11-08", "profile": "dense", "turns": 3, "tasks_accepted": 3, "tasks_parked": 1,
                   "tasks_failed": 1, "drafts": 1, "mail_read": 12, "minutes_busy": 240, "minutes_idle": 540 - 180}
    assert night_stats.record(tmp_path) == []  # once a night
    assert len(state_path(tmp_path, "night-stats.jsonl").read_text().splitlines()) == 1
    assert json.loads(state_path(tmp_path, "night-stats.jsonl").read_text())["turns"] == 3
    from connectonion.cli.commands.rem_status import _nights
    assert "3 accepted · 1 parked · 1 failed" in "\n".join(_nights(service.status(tmp_path)))


def test_a_round_whose_tasks_keep_landing_or_whose_turn_runs_is_working(tmp_path, rem_clock):
    from connectonion.rem.config import prepare
    prepare(tmp_path)
    set_config(tmp_path, ["schedule.times", "01:00,04:00", "schedule.timezone", "UTC"])
    moment = service.now()
    _round(tmp_path, moment.replace(hour=1, minute=0) - timedelta(days=1))
    write_json(state_path(tmp_path, "last-turn.json"), {"result": "running", "started_at": moment.isoformat()})
    assert service.round_state(tmp_path, read_config(tmp_path))["state"] == "working"
    write_json(state_path(tmp_path, "last-turn.json"), {"result": "completed", "started_at": moment.isoformat()})
    write_json(state_path(tmp_path, "runs/run_" + "a" * 32 + ".json"), {"id": "run_" + "a" * 32,
               "phase": "daily-update", "started_at": (moment - timedelta(minutes=20)).isoformat()})
    assert service.round_state(tmp_path, read_config(tmp_path))["state"] == "working"


@pytest.mark.parametrize("recorded", [True, False])
def test_a_turn_that_hit_the_three_hour_cap_after_accepting_work_is_not_a_failure(tmp_path, rem_clock, recorded):
    """rc31 on a real notebook: three capped turns accepted 137, 126 and 217 items, each ending "the next fire
    continues the round", yet Today said "the last 3 turns failed". A capped turn that did work is a normal turn.
    `recorded`: the receipt carries its accepted count; otherwise (older receipts) it is read from the turn's log."""
    import json
    for index, accepted in enumerate((137, 126, 217)):
        log = tmp_path / f"turn-{index}.jsonl"
        log.write_text("".join(json.dumps({"type": "rem.submitted", "outcome": "accepted"}) + "\n" for _ in range(accepted)))
        turn = {"turn_id": str(index), "started_at": f"2026-09-0{index + 5}T00:00:00Z", "result": "timed-out",
                "exit_code": 124, "reason": "Turn exceeded 3 hours; the next fire continues the round", "log": str(log)}
        if recorded:
            turn["accepted"] = accepted
        write_json(state_path(tmp_path, f"turns/{index:03}.json"), turn)
    write_json(state_path(tmp_path, "last-turn.json"), turn)
    assert service.schedule_failure(tmp_path) is None


def test_a_capped_turn_that_accepted_nothing_still_counts_as_failed(tmp_path, rem_clock):
    log = tmp_path / "empty.jsonl"
    log.write_text("")
    for index in range(2):
        turn = {"turn_id": str(index), "started_at": f"2026-09-0{index + 5}T00:00:00Z", "result": "timed-out",
                "exit_code": 124, "reason": "Turn exceeded 3 hours; the next fire continues the round", "log": str(log),
                "accepted": 0}
        write_json(state_path(tmp_path, f"turns/{index:03}.json"), turn)
    write_json(state_path(tmp_path, "last-turn.json"), turn)
    assert service.schedule_failure(tmp_path)["failures"] == 2


def _failed_turns(root, reasons, **extra):
    for index, reason in enumerate(reasons):
        turn = {"turn_id": str(index), "started_at": f"2026-09-0{index + 1}T00:00:00Z", "result": "failed",
                "exit_code": 0, "reason": reason, "accepted": 0, **extra}
        write_json(state_path(root, f"turns/{index:03}.json"), turn)
    write_json(state_path(root, "last-turn.json"), turn)


@pytest.mark.parametrize("extra", [{}, {"error_class": "AttributeError"}])
def test_a_repeated_code_error_is_named_as_one_not_a_retryable_failure(tmp_path, rem_clock, extra):
    """rc35–rc36 on a real notebook: every scheduled turn died on the same AttributeError in `co rem next`, and Today
    said "REM retries by itself; nothing is needed from you". A retry cannot fix a code error. `extra`: older receipts
    carry only the message; newer ones also carry the exception's class."""
    _failed_turns(tmp_path, ["'str' object has no attribute 'values'"] * 6, **extra)
    warning = service.schedule_failure(tmp_path)
    assert warning["failures"] == 6 and warning["code_error"] == 6


@pytest.mark.parametrize("reasons", [
    ["Turn exceeded 3 hours; the next fire continues the round"] * 3,
    ["The turn produced nothing: co rem next passed its deadline 3 times"] * 3,
    ["Permission denied: /outside/.git"] * 3])
def test_timeouts_and_empty_turns_are_not_code_errors(tmp_path, rem_clock, reasons):
    _failed_turns(tmp_path, reasons)
    warning = service.schedule_failure(tmp_path)
    assert warning["failures"] == 3 and not warning.get("code_error")


def test_only_the_newest_run_of_one_code_error_is_counted(tmp_path, rem_clock):
    _failed_turns(tmp_path, ["Permission denied: /outside/.git", "'NoneType' object is not subscriptable",
                             "'str' object has no attribute 'values'", "'str' object has no attribute 'values'"])
    assert service.schedule_failure(tmp_path)["code_error"] == 2


@pytest.mark.parametrize("language,said,calm", [
    ("zh", "夜里的程序出错了（同一个错误 6 次），升级到新版本后会继续", "不需要你做什么"),
    ("en", "The night runner hit a code error 6 times; it resumes after an update", "nothing is needed from you")],
    ids=["zh", "en"])
def test_today_says_a_code_error_honestly(language, said, calm):
    import json
    import re
    from connectonion.rem.reader import TEMPLATE
    from tests.unit.test_rem_reader import _run_reader_js
    function = re.search(r"function turnTrouble\(.*?\n\}", TEMPLATE.read_text(), re.S)[0]
    script = f'uiLanguage = {json.dumps(language)}; const REM = {{status: {{timezone: "UTC"}}}};\n' + function
    script += '\nconsole.log(JSON.stringify(turnTrouble(' + json.dumps({
        "code": "blocked", "failures": 6, "code_error": 6, "since": "2026-11-19T18:15:05+00:00",
        "evidence": "'str' object has no attribute 'values'"}) + ')));'
    output = _run_reader_js(script)
    assert said in output and calm not in output
    assert "has no attribute" not in output     # the raw message stays for whoever debugs it, not on Today


@pytest.mark.parametrize("count", [1, 3])
@pytest.mark.parametrize("code,zh,en", [
    ("workspace_routing", "能否连上", "Codex can connect"),
    ("usage_limit", "用量到上限", "usage limit"),
    ("sign_in", "codex login", "codex login"),
    ("connection", "检查网络", "Check the network"),
    ("tls", "VPN", "VPN"),
])
def test_a_named_cause_says_what_helps(tmp_path, rem_clock, count, code, zh, en):
    """A lost sign-in was told "nothing is needed from you", and a TLS error repeated three times was told to
    wait for a release that fixes it (#3849)."""
    import json
    import re
    from connectonion.cli.commands.rem_status import _today
    from connectonion.rem.reader import TEMPLATE
    from tests.unit.test_rem_reader import _run_reader_js
    if code == "tls":
        _failed_turns(tmp_path, ["private diagnostic"] * count, error_class="SSLError")
    else:
        _failed_turns(tmp_path, [""] * count, exit_code=1, failure_code=code)
    warning = service.schedule_failure(tmp_path)
    assert warning["failure_code"] == code and warning["failures"] == count
    assert not warning["same_error"] and "stuck" not in warning
    cli = " ".join(_today(tmp_path, {"schedule_failure": warning}))
    assert en in cli and "co rem logs" not in cli and "private diagnostic" not in cli
    function = re.search(r"function turnTrouble\(.*?\n\}", TEMPLATE.read_text(encoding="utf-8"), re.S)[0]
    for language, expected in (("zh", zh), ("en", en)):
        said = _run_reader_js(f'uiLanguage = "{language}"; const REM = {{status: {{timezone: "UTC"}}}};\n{function}\n'
                              f'console.log(JSON.stringify(turnTrouble({json.dumps(warning)})));')
        assert expected in said and "nothing is needed" not in said and "不需要你" not in said
