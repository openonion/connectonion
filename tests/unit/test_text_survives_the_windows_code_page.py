"""Chinese, emoji and accents get through co on a computer whose default encoding is not UTF-8.

LLM-Note: Tests for text encoding on Windows

What it tests:
- co outlook / co gmail: inbox, read and send in a real child process with piped output, against a
  service answered in the process, so the bytes a coding agent reads and the bytes the provider gets
  are both checked
- Every place that used the computer's own encoding for a person's words: a handoff's turns and
  names, the Git folder it finds, /export, and the Lark history a listener catches up on

Python on Windows decodes files and pipes with the code page (cp1252 in English, cp936 in Chinese)
unless told otherwise, and Linux and macOS never do, so only the Windows job proves these tests.
"""

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace

import pytest

WORDS = "你好，报价单 🚀 café"

CHILD = textwrap.dedent('''
    import base64, json, sys
    from email import message_from_bytes, policy
    import httpx, httplib2
    WORDS, sent = %r, []

    def graph(method, url, **kwargs):
        if method == "POST":
            sent.append(httpx.Request(method, url, json=kwargs["json"]).read())
            return httpx.Response(202)
        mail = {"id": "m1", "subject": WORDS, "from": {"emailAddress": {"name": WORDS, "address": "a@example.test"}},
                "toRecipients": [], "receivedDateTime": "2026-12-26T08:00:00Z", "isRead": False,
                "bodyPreview": WORDS, "body": {"contentType": "text", "content": WORDS}, "hasAttachments": False}
        if url.endswith("/me"):
            mail = {"mail": "me@example.test", "id": "me"}
        body = mail if "/m1" in url or url.endswith("/me") else {"value": [mail]}
        return httpx.Response(200, content=json.dumps(body, ensure_ascii=False).encode("utf-8"))

    def gmail(self, uri, method="GET", body=None, **_):
        if method == "POST":
            sent.append(base64.urlsafe_b64decode(json.loads(body)["raw"]))
            answer = {"id": "s1"}
        elif "/profile" in uri:
            answer = {"emailAddress": "me@example.test"}
        elif "/messages/" in uri:
            data = base64.urlsafe_b64encode(WORDS.encode("utf-8")).decode()
            answer = {"id": "m1", "threadId": "t1", "labelIds": ["UNREAD"], "snippet": WORDS, "payload": {
                "mimeType": "text/plain", "body": {"data": data}, "headers": [
                    {"name": "Subject", "value": WORDS}, {"name": "From", "value": WORDS + " <a@example.test>"},
                    {"name": "To", "value": "me@example.test"}, {"name": "Date", "value": "Sat, 26 Dec 2026 08:00:00 +0000"}]}}
        else:
            answer = {"messages": [{"id": "m1", "threadId": "t1"}], "resultSizeEstimate": 1}
        return httplib2.Response({"status": "200"}), json.dumps(answer, ensure_ascii=False).encode("utf-8")

    httpx.request = graph
    httplib2.Http.request = gmail
    from connectonion.cli.main import app
    for command in (["inbox"], ["read", "m1"], ["send", "b@example.test", WORDS, WORDS]):
        try:
            app([sys.argv[1], *command], standalone_mode=False)
        except SystemExit as stopped:
            if stopped.code:
                raise
    sys.stdout.flush()
    if sys.argv[1] == "gmail":
        mail = message_from_bytes(sent[0], policy=policy.default)
        got = [mail["subject"], mail.get_content().strip()]
    else:
        mail = json.loads(sent[0].decode("utf-8"))["message"]
        got = [mail["subject"], mail["body"]["content"]]
    assert got == [WORDS, WORDS], ascii(got)
    print("SENT INTACT")
''') % WORDS


@pytest.mark.parametrize("provider", ["outlook", "gmail"])
def test_mail_is_listed_read_and_sent_with_every_character(tmp_path, provider):
    env = {k: v for k, v in os.environ.items()
           if k not in ("PYTHONUTF8", "PYTHONIOENCODING") and not k.startswith(("GOOGLE_", "MICROSOFT_"))}
    config = tmp_path / ".co"
    config.mkdir()
    (config / "keys.env").write_text(
        "MICROSOFT_ACCESS_TOKEN=t\nMICROSOFT_REFRESH_TOKEN=r\nMICROSOFT_SCOPES=Mail.Read,Mail.Send,Mail.ReadWrite\n"
        "MICROSOFT_TOKEN_EXPIRES_AT=2099-12-31T23:59:59Z\nMICROSOFT_EMAIL=me@example.test\n"
        "GOOGLE_ACCESS_TOKEN=t\nGOOGLE_SCOPES=gmail.modify,gmail.send\n"
        "GOOGLE_TOKEN_EXPIRES_AT=2099-12-31T23:59:59Z\nGOOGLE_EMAIL=me@example.test\n", encoding="utf-8")
    env.update(AGENT_CONFIG_PATH=str(config), HOME=str(tmp_path), USERPROFILE=str(tmp_path))
    script = tmp_path / "child.py"
    script.write_text(CHILD, encoding="utf-8")

    done = subprocess.run([sys.executable, str(script), provider], env=env, cwd=tmp_path, capture_output=True,
                          timeout=120)

    shown = done.stdout.decode("utf-8")   # strict: one byte in another encoding fails here
    assert done.returncode == 0, shown + done.stderr.decode("utf-8", "replace")
    assert shown.count(WORDS) >= 3, shown   # the listing, and the subject and body of the mail
    assert "SENT INTACT" in shown


ECHO = "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"


def test_a_handoff_reaches_codex_and_comes_back_in_the_same_words(monkeypatch, tmp_path):
    from connectonion.handoff import opener

    # `-` ends the argv the way codex takes its prompt; the stand-in answers with the bytes it was given.
    monkeypatch.setattr(opener, "_exec", lambda *_: [sys.executable, "-c", ECHO])
    assert opener._codex(WORDS, tmp_path).stdout == WORDS
    assert opener.turn("codex", "s", tmp_path, WORDS, "ho-1a2b3c4d").returncode == 0


def test_a_handoff_is_dated_on_windows_too():
    from connectonion.handoff.opener import _day

    assert _day("2026-12-06T09:00:00Z", "en") == "6 Dec"   # %-d is not a date format on Windows
    assert _day("2026-12-06T09:00:00Z", "zh") == "12月6日"


def test_git_names_and_folders_are_read_as_git_writes_them(monkeypatch, tmp_path):
    from connectonion.cli.commands.handoff_commands import _my_name
    from connectonion.handoff.sessions import _root

    config = tmp_path / "gitconfig"
    config.write_text("[user]\n\tname = 洋葱\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    folder = tmp_path / "报价 项目"
    folder.mkdir()
    subprocess.run(["git", "init", "-q", str(folder)], check=True)

    assert _my_name() == "洋葱"
    assert _root(folder).resolve() == folder.resolve()


def test_export_writes_what_was_said(monkeypatch):
    from connectonion.cli.co_ai.commands import export

    opened = []
    monkeypatch.setattr(export, "_agent", SimpleNamespace(messages=[{"role": "user", "content": WORDS}]))
    monkeypatch.setattr(export.subprocess, "run", lambda command, **_: opened.append(Path(command[-1])))
    export.cmd_export()

    assert WORDS in opened[0].read_text(encoding="utf-8")
    opened[0].unlink()


def test_lark_history_finds_its_chats_after_a_chinese_message(tmp_path):
    from connectonion.inbox.recovery import HistoryRecovery

    received = tmp_path / "received.jsonl"
    received.write_bytes((json.dumps({"id": "1", "chat": "oc_1", "text": WORDS}, ensure_ascii=False) + "\n").encode("utf-8"))
    (tmp_path / "tmp").mkdir()
    inbox = SimpleNamespace(root=tmp_path, tmp=tmp_path / "tmp", received=received, log=lambda _line: None)

    assert ("chat", "oc_1") in dict(HistoryRecovery(None, inbox, started_at=1)._containers())
