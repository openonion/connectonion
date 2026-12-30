"""Explicit offline WeChat sources (#4843). No native client or user profile."""
import json
import sqlite3

import pytest
from typer.testing import CliRunner
from connectonion.cli.commands import wechat_commands as wc
from connectonion.cli.main import app
from scripts.check_wechat_snapshot import fixture


@pytest.fixture
def source(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "授权 副本 #1"
    data = fixture(root)
    fixture(root, "测试 B", "隔离数据")
    monkeypatch.setattr(wc.platform, "system", lambda: "Windows")
    for name in ("_setup", "_ready", "_probe_container", "_read_key", "capture_keys"):
        monkeypatch.setattr(wc, name, lambda *a, **kw: pytest.fail("native access"))
    return root, data


def run(*args, code=0):
    result = CliRunner().invoke(app, ["wechat", *map(str, args)], terminal_width=200)
    assert result.exit_code == code, (result.exception, result.output)
    return result.output


def use(source, *args, code=0):
    return run("--snapshot", source[0], "--account", "测试 A", *args, code=code)


def test_windows_needs_explicit_source(source):
    assert "--snapshot" in run(code=2)
    assert "--account" in run("--snapshot", source[0], "doctor", code=2)
    assert "Windows" in run("--help")


def test_accounts_and_order(source):
    assert "wx_a" in use(source)
    assert "offline" in use(source, "doctor").lower()
    assert "合同已签" in use(source, "read", "1", "--limit", "1")
    assert "合同草稿" not in use(source, "read", "wx_a", "--limit", "1")
    assert "wx_b" in use(source, "read", "小林", code=2)
    assert json.loads(use(source, "contacts", "--search", "小林", "--json"))["matched"] == 2
    result = run("--snapshot", source[0], "--account", "测试 B", "search", "隔离")
    assert "隔离数据" in result and "合同已签" not in result
    assert "隔离数据" not in use(source, "search", "隔离")


@pytest.mark.parametrize("account", ["../测试 B", "..", "C:drive", "dir\\nested", "CON", "missing", "测试 A."])
def test_bad_account(source, account):
    assert "account" in run("--snapshot", source[0], "--account", account, code=2).lower()


@pytest.mark.parametrize("kind", ["missing", "unsupported", "locked", "empty", "view", "broken", "sidecar"])
def test_no_partial_history(source, kind):
    file = source[1] / "message/message_1.db"
    db = sqlite3.connect(file)
    try:
        if kind == "locked":
            db.execute("BEGIN EXCLUSIVE")
        elif kind == "view":
            db.executescript("DROP TABLE Name2Id; CREATE VIEW Name2Id AS SELECT 'x' AS user_name")
        else:
            db.close()
            if kind == "missing":
                file.unlink()
                file.with_name("message_0.db").unlink()
            elif kind == "sidecar":
                file.with_name(file.name + "-wal").touch()
            else:
                file.write_bytes({"unsupported": b"unreadable"*32, "empty": b"", "broken": b"SQLite format 3\0"*32}[kind])
        out = use(source, "search", "合同", code=2)
        assert "合同已签" not in out and "snapshot" in out.lower()
        assert {"missing": "missing", "locked": "locked", "sidecar": "sidecar", "view": "schema"}.get(kind, "unsupported") in out.lower()
        if kind == "locked":
            assert "locked" in out.lower()
    finally:
        db.close()


def test_reject_link(source, tmp_path):
    file = source[1] / "message/message_1.db"
    other = file.rename(tmp_path / "external.db")
    try:
        file.symlink_to(other)
    except OSError:
        pytest.skip("links unavailable")
    assert "link" in use(source, "read", "wx_a", code=2).lower()


def test_snapshot_cannot_run_mac_setup(source):
    assert "snapshot" in use(source, "key", "capture", code=2).lower()


@pytest.mark.parametrize("root", ["relative", "//server/share", r"\\server\share", "C:relative", "/tmp/../tmp"])
def test_reject_nonlocal_or_ambiguous_root(source, root):
    assert "absolute local" in run("--snapshot", root, "--account", "测试 A", code=2)


def test_empty_message_tables_are_not_valid_history(source):
    from contextlib import closing
    for file in (source[1] / "message").glob("message_*.db"):
        with closing(sqlite3.connect(file)) as db, db:
            table = db.execute("SELECT name FROM sqlite_master WHERE name LIKE 'Msg_%'").fetchone()[0]
            db.execute(f'DELETE FROM "{table}"')
    for command in [("doctor",), ("search", "合同")]:
        assert "empty" in use(source, *command, code=2).lower()


def test_account_must_not_cross_hard_link(source):
    file = source[1] / "message/message_1.db"
    file.unlink()
    try:
        file.hardlink_to(source[0] / "测试 B/db_storage/message/message_0.db")
    except OSError:
        pytest.skip("hard links unavailable")
    assert "link" in use(source, "search", "隔离", code=2).lower()


@pytest.mark.parametrize("root", [r"\/server/share/copy", r"/\server/share/copy", r"\\?\C:\copy",
                                  r"\\server\share\copy", "//server/share/copy", r"C:\授权 副本"])
def test_windows_drive_probe_only_for_local_drive_syntax(monkeypatch, root):
    """Use Windows path parsing on every OS, never call a real drive or network API."""
    import ctypes
    from pathlib import PureWindowsPath
    from types import SimpleNamespace
    from connectonion.useful_tools import wechat_snapshot as snapshot

    probes = []

    def mapped_drive(anchor):
        probes.append(anchor)
        return 4  # DRIVE_REMOTE

    monkeypatch.setattr(snapshot, "Path", PureWindowsPath)
    monkeypatch.setattr(snapshot, "os", SimpleNamespace(name="nt"))
    kernel = SimpleNamespace(GetDriveTypeW=mapped_drive)
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(kernel32=kernel), raising=False)
    with pytest.raises(snapshot.SnapshotError, match="local"):
        snapshot.query(root, "测试 A", "doctor")
    assert probes == (["C:\\"] if root.startswith("C:") else [])
