"""`co lark send`, `reply` and `consume` deliver Markdown as formatting, as the docs say.

`Feishu.send` could; the commands always told it `plain`, so `**ready**` reached
the chat with its asterisks. Lark is faked at the HTTP layer.
"""

import json
import sys
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands import listen_commands
from connectonion.cli.main import app
from connectonion.inbox import Inbox, Message
from connectonion.inbox import feishu as feishu_module


@pytest.fixture
def wire(monkeypatch, tmp_path):
    """The (msg_type, content) of every message Lark was asked to post."""
    monkeypatch.setenv("LARK_APP_ID", "cli_a1b2c3d4e5f6")
    monkeypatch.setenv("LARK_APP_SECRET", "s3cret")
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path / "inbox"))
    posted = []

    def post(url, json=None, headers=None, timeout=None):
        if "tenant_access_token" in url:
            return _ok({"tenant_access_token": "t", "expire": 7200})
        if "msg_type" in json:
            posted.append((json["msg_type"], json["content"]))
        return _ok({"data": {"message_id": "om_new"}})

    monkeypatch.setattr(feishu_module.requests, "post", post)
    Inbox("lark").deliver(Message(id="om_1", chat="oc_a", sender="on_x", text="hi", at="2026-09-02T10:00:00Z"))
    return posted


def _ok(body):
    return SimpleNamespace(status_code=200, json=lambda: {"code": 0, **body})


FORMATTED = [("post", json.dumps({"zh_cn": {"content": [[{"tag": "md", "text": "**ready**"}]]}}))]
AS_TYPED = [("text", json.dumps({"text": "**ready**"}))]


@pytest.mark.parametrize("to", [["send", "oc_a"], ["reply", "om_1"]])
@pytest.mark.parametrize("flag, expected", [([], FORMATTED), (["--plain"], AS_TYPED)])
def test_send_and_reply_format_markdown_unless_told_plain(wire, to, flag, expected):
    result = CliRunner().invoke(app, ["lark", *to, "**ready**", *flag])
    assert result.exit_code == 0, result.output
    assert wire == expected


def test_consume_formats_the_commands_answer(wire, monkeypatch):
    monkeypatch.setattr(Inbox, "ensure_listener", lambda self, **_: 1)
    listen_commands.handle_consume("lark", [sys.executable, "-c", "print('**ready**')"], once=True)
    assert wire == FORMATTED
