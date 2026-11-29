"""A round start that passes the deadline resumes instead of looping, and Today says when a source went quiet (#3524).

2026-11-29 on the owner's notebook: from 11-24 no round could start. Each start listed every
correspondent since the last round in one call and saved nothing until the end; it passed
co rem next's ten-minute deadline, was held for six hours, and the next start had an even longer
window. No mail and no WeChat were read for six days, and Today said nothing; the owner found it.
Fictional data.
"""

import json
import re
from datetime import timedelta

import pytest

from connectonion.rem import native_round, service
from connectonion.rem.files import read_json, state_path, write_json


# --- a round start resumes after the steps it finished -------------------------------------------------

def test_an_interrupted_round_start_does_not_redo_a_finished_upkeep_step(tmp_path, rem_clock):
    calls = []

    def step():
        calls.append(1)
        return ["people/wren-pike.md"]

    assert native_round._upkeep(tmp_path, "people basics", step) == ["people/wren-pike.md"]
    # The start was interrupted after this step; the next attempt replays what it returned.
    assert native_round._upkeep(tmp_path, "people basics", step) == ["people/wren-pike.md"]
    assert calls == [1]


def test_a_finished_round_start_clears_its_upkeep_record_so_the_next_runs_every_step(tmp_path, rem_clock):
    native_round._upkeep(tmp_path, "tidy", lambda: None)
    state_path(tmp_path, native_round.UPKEEP).unlink()  # what prepare does once the round is saved
    calls = []
    native_round._upkeep(tmp_path, "tidy", lambda: calls.append(1))
    assert calls == [1]


def test_an_old_upkeep_record_is_not_trusted(tmp_path, rem_clock):
    old = (service.now() - timedelta(hours=native_round.UPKEEP_HOURS + 1)).isoformat()
    write_json(state_path(tmp_path, native_round.UPKEEP), {"tidy": {"at": old, "value": None}})
    calls = []
    native_round._upkeep(tmp_path, "tidy", lambda: calls.append(1))
    assert calls == [1]


# --- the correspondent listing saves each mailbox before the next ----------------------------------------

class Interrupted(Exception):
    pass


def test_a_listing_interrupted_on_the_second_mailbox_keeps_the_first_mailboxs_cursor(tmp_path, monkeypatch, rem_clock):
    from connectonion.rem import mail, people_pages
    listed = []

    def list_all(client, start, end, **_):
        listed.append(client)
        if client == "outlook-client":
            raise Interrupted("the deadline interrupted the start")
        return []

    monkeypatch.setattr(mail, "_list_all", list_all)
    monkeypatch.setattr(people_pages, "_map", lambda root: {"people": [], "owner": {"addresses": []}})
    since = service.now() - timedelta(days=6)
    with pytest.raises(Interrupted):
        people_pages.correspondents_since(tmp_path, {"gmail": "gmail-client", "outlook": "outlook-client"},
                                          since=since, lock_held=True)
    cursor = read_json(state_path(tmp_path, "people/refresh.json"), {})
    assert "gmail" in cursor and "outlook" not in cursor


# --- status names a source that went quiet ------------------------------------------------------------

def _subscribed(root, monkeypatch):
    sources = {"gmail": {"kind": "gmail", "enabled": True, "consented": True},
               "wechat": {"kind": "wechat", "enabled": True, "consented": True},
               "codex": {"kind": "codex", "enabled": True, "consented": True}}
    monkeypatch.setattr(service, "subscriptions", lambda _root: sources)


def _run(started, **counts):
    return {"id": f"run_{started}", "started_at": started, "phase": "daily-update",
            "batch": {"items_by_source": counts}}


def test_a_mailbox_quiet_for_six_days_is_named_with_its_last_read(tmp_path, monkeypatch, rem_clock):
    _subscribed(tmp_path, monkeypatch)
    six = (service.now() - timedelta(days=6)).isoformat()
    logs = [_run((service.now() - timedelta(hours=2)).isoformat(), codex=40), _run(six, gmail=12, wechat=3)]
    rows = {row["source"]: row for row in service.stale_sources(tmp_path, logs)}
    assert rows["gmail"]["days"] == 6 and rows["gmail"]["last"] == six
    assert rows["wechat"]["days"] == 6
    assert "codex" not in rows  # coding sessions follow the owner's own work, not a cadence


def test_a_source_read_yesterday_is_not_named(tmp_path, monkeypatch, rem_clock):
    _subscribed(tmp_path, monkeypatch)
    logs = [_run((service.now() - timedelta(hours=20)).isoformat(), gmail=4, wechat=1)]
    assert service.stale_sources(tmp_path, logs) == []


def test_a_held_round_is_given_as_the_reason(tmp_path, monkeypatch, rem_clock):
    _subscribed(tmp_path, monkeypatch)
    write_json(state_path(tmp_path, "round-held.json"),
               {"reason": "co rem next passed its deadline 5 times in a row while starting a new round"})
    logs = [_run((service.now() - timedelta(days=6)).isoformat(), gmail=12)]
    row = next(row for row in service.stale_sources(tmp_path, logs) if row["source"] == "gmail")
    assert row["held"].startswith("co rem next passed its deadline")


def test_a_read_failure_after_the_last_good_read_is_given(tmp_path, monkeypatch, rem_clock):
    _subscribed(tmp_path, monkeypatch)
    failed = {"id": "run_f", "started_at": (service.now() - timedelta(hours=1)).isoformat(), "phase": "sync",
              "source_failures": [{"source": "wechat", "error": "Wechat read failed: RemError"}]}
    logs = [failed, _run((service.now() - timedelta(days=7)).isoformat(), wechat=2)]
    row = next(row for row in service.stale_sources(tmp_path, logs) if row["source"] == "wechat")
    assert row["error"] == "Wechat read failed: RemError" and row["days"] == 7


# --- Today says it first in the night card, honestly ------------------------------------------------

def _today(language, rows, next_run="2026-11-30T01:00+11:00"):
    """Today's quiet-source lines as text, with the fix button's label where there is one."""
    from connectonion.rem.reader import TEMPLATE
    from tests.unit.test_rem_reader import _run_reader_js
    source = TEMPLATE.read_text()
    consts = "".join(re.search(rf"const {name} = .*?;\n", source, re.S)[0]
                     for name in ("SOURCE_NAMES", "SOURCE_MAIL", "SOURCE_FIX"))
    functions = "".join(re.search(rf"function {name}\(.*?\n\}}\n", source, re.S)[0]
                        for name in ("staleGroups", "staleSentence", "staleSources", "sourceFixButton"))
    script = (f"uiLanguage = {json.dumps(language)};\n"
              "function icon() { return null; }\n"
              "function el(tag, props, children) {\n"
              "  if (tag === 'button') return '[' + props.text + ']';\n"
              "  if (!children) return props.text;\n"
              "  const parts = children.filter(Boolean);\n"
              "  return tag === 'div' ? parts : parts.join(' ');\n"
              "}\n"
              f"const REM = {{status: {{timezone: 'Australia/Sydney', next_run: {json.dumps(next_run)}, "
              f"stale_sources: {json.dumps(rows)}}}}};\n" + consts + functions
              + "\nconsole.log(JSON.stringify(staleSources()));")
    return _run_reader_js(script)


SIX = {"source": "gmail", "kind": "gmail", "last": "2026-11-23T09:00:00+00:00", "days": 6}
WECHAT_SIX = {**SIX, "source": "wechat", "kind": "wechat"}


def test_today_names_a_quiet_mailbox_in_chinese_with_its_last_day():
    assert _today("zh", [SIX]) == ["Gmail 已经 6 天没有读到新邮件 · 上次 11/23。"]


def test_sources_quiet_since_the_same_day_share_one_line():
    assert _today("zh", [SIX, WECHAT_SIX]) == ["Gmail 和微信已经 6 天没有读到新内容 · 上次 11/23。"]


def test_different_days_get_their_own_lines_the_longest_silence_first():
    nine = {**WECHAT_SIX, "last": "2026-11-20T09:00:00+00:00", "days": 9}
    lines = _today("zh", [SIX, nine])
    assert [line.split("已经")[0] for line in lines] == ["微信", "Gmail "]


def test_a_held_round_is_the_cause_on_the_same_line_not_will_retry():
    line = _today("zh", [{**SIX, "held": "co rem next passed its deadline 5 times"}])[0]
    assert line == "Gmail 已经 6 天没有读到新邮件 · 上次 11/23：后台卡住了，恢复后会接着读。"


def test_a_failed_read_promises_the_next_round_only_when_one_is_scheduled():
    failed = {**SIX, "error": "Gmail read failed: timeout"}
    assert _today("zh", [failed])[0].endswith("：上次读取出错，下一轮会再读。")
    assert "下一轮会再读" not in _today("zh", [failed], next_run=None)[0]


def test_an_expired_sign_in_offers_the_reconnect_button():
    expired = {**SIX, "error": "Gmail read failed: invalid_grant (token expired)", "fix": "gmail_auth",
               "command": "co auth google"}
    assert _today("zh", [expired]) == ["Gmail 已经 6 天没有读到新邮件 · 上次 11/23：需要你重新登录一次。 [重新连接 Gmail]"]


def test_nothing_is_said_when_no_source_is_quiet():
    assert _today("zh", []) is None


# --- status says which fix only the owner can make ---------------------------------------------------

def test_an_expired_mailbox_sign_in_maps_to_the_fixed_reconnect_kind(tmp_path, monkeypatch, rem_clock):
    from connectonion.rem.coverage import FIX_COMMANDS
    _subscribed(tmp_path, monkeypatch)
    failed = {"id": "run_f", "started_at": (service.now() - timedelta(hours=1)).isoformat(), "phase": "sync",
              "source_failures": [{"source": "gmail", "error": "Gmail read failed: invalid_grant"}]}
    logs = [failed, _run((service.now() - timedelta(days=6)).isoformat(), gmail=4)]
    row = next(row for row in service.stale_sources(tmp_path, logs) if row["source"] == "gmail")
    assert row["fix"] == "gmail_auth" and row["command"] == FIX_COMMANDS["gmail_auth"] == "co auth google"


def test_a_timeout_is_not_offered_a_reconnect(tmp_path, monkeypatch, rem_clock):
    _subscribed(tmp_path, monkeypatch)
    failed = {"id": "run_f", "started_at": (service.now() - timedelta(hours=1)).isoformat(), "phase": "sync",
              "source_failures": [{"source": "gmail", "error": "Gmail read failed: timeout"}]}
    logs = [failed, _run((service.now() - timedelta(days=6)).isoformat(), gmail=4)]
    row = next(row for row in service.stale_sources(tmp_path, logs) if row["source"] == "gmail")
    assert "fix" not in row
