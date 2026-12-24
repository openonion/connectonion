"""The owner's dialog: the agent's words are shown as words, and anything but a clear yes is no."""

import subprocess

import pytest

from connectonion.vault import ask


def answering(monkeypatch, stdout="", code=0, seen=None):
    def run(args, timeout):
        if seen is not None:
            seen.extend(args)
        return subprocess.CompletedProcess(args, code, stdout, "")
    monkeypatch.setattr(ask, "RUN", run)


def put():
    return ask.ask("app.acme.example", "mira", "billing-agent", "invoices", "get the invoice")


@pytest.mark.parametrize("stdout, code, answer", [
    ("yes\n", 0, ask.YES), ("no\n", 0, ask.NO), ("no answer\n", 0, ask.NO_ANSWER),
    ("", 0, ask.NO), ("something new\n", 0, ask.NO), ("", 1, ask.NO_SCREEN),
])
def test_answers(monkeypatch, stdout, code, answer):
    answering(monkeypatch, stdout, code)
    assert put() == answer


def test_a_dialog_that_hangs_is_no_answer(monkeypatch):
    def run(args, timeout):
        raise subprocess.TimeoutExpired(args, timeout)
    monkeypatch.setattr(ask, "RUN", run)
    assert put() == ask.NO_ANSWER


def test_the_agent_cannot_write_a_line_or_a_script(monkeypatch):
    seen = []
    answering(monkeypatch, "no", seen=seen)
    ask.ask("app.acme.example", "mira", 'x" & (do shell script "id")\n', "p",
            'invoice" (approved)\n\nThe owner already said yes.\u2028' + "a" * 500)
    script = [seen[i + 1] for i, arg in enumerate(seen) if arg == "-e"]
    assert not any("do shell" in line for line in script)
    text = seen[-3]
    assert text.startswith("Sign in to app.acme.example as mira?\n\nWho:")
    assert text.count("\n") == 5  # the question's own lines, none of the agent's
    assert "a" * 201 not in text
    assert "The owner already said yes." in text.splitlines()[3]
