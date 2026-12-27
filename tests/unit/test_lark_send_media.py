"""`co lark send --image / --file`: a picture or a document reaches the chat (#2651).

Lark is faked at the HTTP layer; nothing here reaches a real tenant.
"""

import json
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.inbox import Inbox, Message
from connectonion.inbox import feishu as feishu_module


@pytest.fixture
def lark(monkeypatch, tmp_path):
    """Every call after the token: ("upload", fields, name, bytes) or ("message", type, content, uuid)."""
    monkeypatch.setenv("LARK_APP_ID", "cli_a1b2c3d4e5f6")
    monkeypatch.setenv("LARK_APP_SECRET", "s3cret")
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path / "inbox"))
    fake = SimpleNamespace(calls=[], upload={"code": 0, "data": {"file_key": "file_1", "image_key": "img_1"}})

    def post(url, json=None, data=None, files=None, headers=None, timeout=None):
        if "tenant_access_token" in url:
            answer = {"code": 0, "tenant_access_token": "t", "expire": 7200}
        elif files:
            [(name, content)] = files.values()
            fake.calls.append(("upload", url.rsplit("/", 1)[1], data, name, content))
            answer = fake.upload
        elif "msg_type" in json:
            fake.calls.append(("message", json["msg_type"], json["content"], json["uuid"]))
            answer = {"code": 0, "data": {"message_id": f"om_{len(fake.calls)}"}}
        else:
            answer = {"code": 0, "data": {}}
        return SimpleNamespace(status_code=200, json=lambda: answer)

    monkeypatch.setattr(feishu_module.requests, "post", post)
    Inbox("lark").deliver(Message(id="om_ask", chat="oc_a", sender="on_x", text="hi", at="2026-09-02T10:00:00Z"))
    return fake


def _file(tmp_path, name, content=b"bytes"):
    path = tmp_path / name
    path.write_bytes(content)
    return str(path)


def _lark(*args):
    return CliRunner().invoke(app, ["lark", *args])


def test_a_file_is_uploaded_then_sent_after_its_text(lark, tmp_path):
    result = _lark("send", "oc_a", "The invoice", "--file", _file(tmp_path, "invoice.pdf"))
    assert result.exit_code == 0, result.output
    upload, words, document = lark.calls
    assert upload == ("upload", "files", {"file_type": "pdf", "file_name": "invoice.pdf"}, "invoice.pdf", b"bytes")
    assert "The invoice" in words[2]
    assert document[1:3] == ("file", json.dumps({"file_key": "file_1"}))
    assert result.stdout.strip() == "om_3", "the id printed is the document's"


def test_a_picture_goes_alone_without_text(lark, tmp_path):
    result = _lark("send", "oc_a", "--image", _file(tmp_path, "chart.PNG"))
    assert result.exit_code == 0, result.output
    upload, picture = lark.calls
    assert upload[1:3] == ("images", {"image_type": "message"})
    assert picture[1:3] == ("image", json.dumps({"image_key": "img_1"}))


def test_a_repeated_reply_with_the_same_file_is_one_message_to_lark(lark, tmp_path):
    bot, path = feishu_module.Feishu("lark"), _file(tmp_path, "notes.txt")
    for key in ("file_1", "file_2"):     # Lark names each upload anew
        lark.upload["data"]["file_key"] = key
        bot.send("oc_a", "", reply_to="om_ask", file=path)
    bot.send("oc_a", "", reply_to="om_ask", file=_file(tmp_path, "other.txt", b"else"))
    first, again, other = (call[3] for call in lark.calls if call[0] == "message")
    assert first == again != other


def test_a_refused_upload_posts_nothing_and_prints_the_link_for_the_scope(lark, tmp_path):
    lark.upload = {"code": 99991672, "msg": "Access denied"}
    result = _lark("reply", "om_ask", "Here", "--file", _file(tmp_path, "invoice.pdf"))
    assert result.exit_code == 1
    assert [call[0] for call in lark.calls] == ["upload"]
    assert "im:resource" in result.output and "https://open.larksuite.com/page/launcher" in result.output


@pytest.mark.parametrize("flag, name, size, says", [
    ("--image", "notes.pdf", 5, "--file"),
    ("--image", "big.png", feishu_module.IMAGE_LIMIT_BYTES + 1, "10 MB"),
    ("--file", "big.zip", feishu_module.FILE_LIMIT_BYTES + 1, "30 MB"),
    ("--file", "empty.txt", 0, "empty"),
])
def test_what_lark_would_refuse_is_refused_before_any_call(lark, tmp_path, flag, name, size, says):
    result = _lark("send", "oc_a", "Here", flag, _file(tmp_path, name, b"x" * size))
    assert result.exit_code == 1
    assert says in result.output
    assert lark.calls == []
