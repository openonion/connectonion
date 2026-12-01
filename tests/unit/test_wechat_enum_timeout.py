"""A WeChat data folder that never lists must not hang REM (#3489 follow-up).

On a Mac where macOS' privacy check (or a wedged volume) makes the directory read block, `co rem status`
sat in `os_scandir -> __opendir2 -> open$NOCANCEL` for 51 minutes. These tests pin the contract: every
readdir on WeChat's container has a deadline, a timeout is recorded as a readable reason, the presence
check is a stat, and a folder that already timed out is not scanned a second time.
"""
import json
import threading
import time

import pytest

from connectonion.rem import coverage as rem_coverage
from connectonion.useful_tools import bounded_fs, wechat


@pytest.fixture(autouse=True)
def _fresh_deadlines(tmp_path, monkeypatch):
    """A timeout is remembered for a while; each test starts from a clean slate on its own disk record."""
    bounded_fs.reset()
    monkeypatch.setattr(wechat, "BLOCKED_CACHE", tmp_path / "blocked.json")
    yield
    bounded_fs.reset()


def test_a_remembered_block_spares_the_next_command_the_deadline(tmp_path, monkeypatch):
    """The first status pays the deadline; a second command in the same few minutes answers at once (#3523)."""
    container = tmp_path / "xwechat_files"
    container.mkdir()
    release = threading.Event()
    monkeypatch.setattr(wechat, "WECHAT_CONTAINER", container)
    monkeypatch.setattr(wechat, "ACCOUNT_CACHE", tmp_path / "account.json")
    monkeypatch.setattr(wechat, "DEFAULT_TIMEOUT", 0.2)
    monkeypatch.setattr(bounded_fs.os, "scandir", _blocking(release))
    try:
        assert wechat.db_storage_in_use() is None
        first = wechat.container_problem()
        assert "timed out after 0.2s" in first
        bounded_fs.reset()  # a new process: the in-memory memory is gone, the disk one is not
        started = time.monotonic()
        assert wechat.db_storage_in_use() is None
        elapsed = time.monotonic() - started
    finally:
        release.set()
    assert elapsed < 0.1, f"a remembered block still waited {elapsed:.2f}s"
    assert wechat.container_problem() == first
    # `co wechat doctor` asks again by hand: the record goes, the look runs.
    wechat.forget_block()
    assert wechat.remembered_block() is None


def _blocking(release, calls=None):
    """A scandir that never returns until `release` is set, like a wedged WeChat folder."""
    def scan(path):
        if calls is not None:
            calls.append(str(path))
        release.wait(30)
        return []
    return scan


def _refuse(path):
    raise AssertionError("a stat-only path reached scandir")


def test_a_wedged_folder_returns_within_the_deadline_and_records_why(tmp_path, monkeypatch):
    """The REM coverage probe for a wedged folder returns in the deadline, with the reason in the line."""
    container = tmp_path / "xwechat_files"
    container.mkdir()
    release = threading.Event()
    monkeypatch.setattr(wechat, "WECHAT_CONTAINER", container)
    monkeypatch.setattr(wechat, "ACCOUNT_CACHE", tmp_path / "account.json")
    monkeypatch.setattr(wechat, "DEFAULT_TIMEOUT", 0.2)
    monkeypatch.setattr(bounded_fs.os, "scandir", _blocking(release))
    try:
        started = time.monotonic()
        found = rem_coverage.source_coverage("wechat", {"kind": "wechat", "enabled": True})
        elapsed = time.monotonic() - started
    finally:
        release.set()
    assert elapsed < 1.5, f"the status probe took {elapsed:.1f}s on a folder that never lists"
    reason = found["skipped"][0]["reason"]
    assert "timed out after 0.2s" in reason and "skipped" in reason
    assert found["skipped"][0]["fix"] == "co wechat doctor"
    assert "co wechat doctor" in found["line"]


def test_presence_is_a_stat_and_never_lists_the_folder(tmp_path, monkeypatch):
    """Telling whether WeChat is here is one stat: no readdir, so no TCC prompt and no hang."""
    container = tmp_path / "xwechat_files"
    monkeypatch.setattr(wechat, "WECHAT_CONTAINER", container)
    monkeypatch.setattr(bounded_fs.os, "scandir", _refuse)
    assert wechat.wechat_present() is False
    container.mkdir()
    assert wechat.wechat_present() is True


def test_a_saved_account_is_used_with_stat_only(tmp_path, monkeypatch):
    """Once an account is known, finding it again is a stat on its db_storage — never a scan."""
    container = tmp_path / "xwechat_files"
    storage = container / "wxid_me_ab12" / "db_storage"
    (storage / "session").mkdir(parents=True)
    monkeypatch.setattr(wechat, "WECHAT_CONTAINER", container)
    monkeypatch.setattr(wechat, "ACCOUNT_CACHE", tmp_path / "account.json")
    wechat.remember_db_storage(storage)
    monkeypatch.setattr(bounded_fs.os, "scandir", _refuse)
    assert wechat.db_storage_in_use() == storage


def test_a_folder_that_timed_out_is_not_scanned_again(tmp_path, monkeypatch):
    """One wedged attempt per process window: a second call returns at once instead of leaking a thread."""
    container = tmp_path / "xwechat_files"
    container.mkdir()
    release = threading.Event()
    calls = []
    monkeypatch.setattr(wechat, "WECHAT_CONTAINER", container)
    monkeypatch.setattr(wechat, "ACCOUNT_CACHE", tmp_path / "account.json")
    monkeypatch.setattr(wechat, "DEFAULT_TIMEOUT", 0.2)
    monkeypatch.setattr(bounded_fs.os, "scandir", _blocking(release, calls))
    try:
        assert wechat.db_storage_in_use() is None
        started = time.monotonic()
        assert wechat.db_storage_in_use() is None
        again = time.monotonic() - started
    finally:
        release.set()
    assert calls == [str(container)]
    assert again < 0.1, f"the second look waited {again:.1f}s instead of using the recorded timeout"


def test_discovery_picks_the_account_wechat_wrote_last_and_saves_it(tmp_path, monkeypatch):
    """The one shallow look picks the newest account (not alphabetical) and saves it for the next call."""
    import os
    root = tmp_path / "xwechat_files"
    for name, age in (("wxid_aaa_old", 3600), ("wxid_zzz_new", 0)):
        session = root / name / "db_storage" / "session"
        session.mkdir(parents=True)
        (session / "session.db").write_bytes(b"x")
        stamp = time.time() - age
        os.utime(session / "session.db", (stamp, stamp))
    monkeypatch.setattr(wechat, "WECHAT_CONTAINER", root)
    monkeypatch.setattr(wechat, "ACCOUNT_CACHE", tmp_path / "account.json")
    assert wechat.db_storage_in_use() == root / "wxid_zzz_new" / "db_storage"
    saved = json.loads((tmp_path / "account.json").read_text())["db_storage"]
    assert saved == str(root / "wxid_zzz_new" / "db_storage")


def test_listing_message_databases_records_the_timeout(tmp_path, monkeypatch):
    """A message folder that will not list is one recorded skip, not a silent zero and not a hang."""
    storage = tmp_path / "db_storage"
    (storage / "message").mkdir(parents=True)
    release = threading.Event()
    monkeypatch.setattr(wechat, "DEFAULT_TIMEOUT", 0.2)
    monkeypatch.setattr(bounded_fs.os, "scandir", _blocking(release))
    try:
        found = wechat.message_coverage(storage)
    finally:
        release.set()
    assert found["found"] == 0 and found["read"] == 0
    assert "timed out after 0.2s" in found["skipped"][0]["reason"]
    assert found["skipped"][0]["fix"] == "co wechat doctor"


def test_co_wechat_probe_reports_the_deadline_without_hanging(tmp_path, monkeypatch):
    """`co wechat`'s own probe (doctor, chats) uses the same deadline and says why it gave up."""
    from connectonion.cli.commands import wechat_commands as cli
    container = tmp_path / "xwechat_files"
    container.mkdir()
    release = threading.Event()
    monkeypatch.setattr(wechat, "WECHAT_CONTAINER", container)
    monkeypatch.setattr(wechat, "ACCOUNT_CACHE", tmp_path / "account.json")
    monkeypatch.setattr(bounded_fs.os, "scandir", _blocking(release))
    try:
        started = time.monotonic()
        status, account = cli._container_status(timeout=0.2)
        elapsed = time.monotonic() - started
    finally:
        release.set()
    assert (status, account) == ("blocked", None)
    assert elapsed < 1.5, f"the probe took {elapsed:.1f}s on a folder that never lists"
    assert "timed out after 0.2s" in wechat.container_problem()
