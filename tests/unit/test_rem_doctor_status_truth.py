"""#3864: doctor and status say what is true for the reader."""
from connectonion.cli.commands.rem_output import doctor_board
from connectonion.rem import morning


def test_page_findings_are_counted_apart_from_setup():
    board = doctor_board([
        {"check": "co CLI", "ok": True, "detail": "co"},
        {"check": "non-person page", "ok": False, "page": True, "detail": "people/npm.md", "fix": "Review"},
        {"check": "unit link", "ok": False, "page": True, "detail": "people/a.md → orgs/x.md", "fix": "Correct"},
    ])
    assert "setup: every check passes" in board
    assert "2 notebook pages to review" in board
    assert "checks need a fix" not in board


def test_an_unused_sender_and_no_morning_channel_are_not_passes(monkeypatch, tmp_path):
    monkeypatch.setattr(morning, "read_config", lambda root: {"notify": {"channel": "none", "target": ""}})
    monkeypatch.setattr(morning, "sender_status", lambda: [
        {"channel": "telegram", "configured": False, "next": "co telegram check"},
        {"channel": "lark", "configured": True, "next": "co rem config set notify.channel lark"}])
    monkeypatch.setattr(morning, "_markers", lambda root: {})
    rows = {row["check"]: row for row in morning.doctor(tmp_path)}
    assert rows["morning sender telegram"]["ok"] is None
    assert rows["morning sender lark"]["ok"] is True
    assert rows["morning channel"]["ok"] is None
    assert "no morning note is sent" in rows["morning channel"]["detail"]
    board = doctor_board(list(rows.values()))
    assert "✓ morning sender telegram" not in board and "✓ morning channel" not in board
