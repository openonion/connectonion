"""`co lark download <message id>`: open what somebody sent the bot (#2651).

The inbox kept a key and a name, so an agent knew a file came and could not
read it. Lark is faked at the HTTP layer.
"""

from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.inbox import Inbox, Message
from connectonion.inbox import feishu as feishu_module


@pytest.fixture
def lark(monkeypatch, tmp_path):
    """Files by key: bytes, or the error body Lark answers with. `asked` is each URL's tail."""
    monkeypatch.setenv("LARK_APP_ID", "cli_a1b2c3d4e5f6")
    monkeypatch.setenv("LARK_APP_SECRET", "s3cret")
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path / "inbox"))
    fake = SimpleNamespace(files={}, asked=[], content_type="application/octet-stream", tokens=0)

    def post(url, **_):
        fake.tokens += 1
        return SimpleNamespace(status_code=200, json=lambda: {"code": 0, "tenant_access_token": "t", "expire": 7200})

    def get(url, headers=None, stream=False, timeout=None):
        fake.asked.append(url.split("/messages/")[1])
        held = fake.files[url.split("/resources/")[1].split("?")[0]]
        held = held.pop(0) if isinstance(held, list) else held
        if isinstance(held, dict):
            return SimpleNamespace(status_code=400, json=lambda: held)
        return SimpleNamespace(status_code=200, headers={"Content-Type": fake.content_type},
                               iter_content=lambda size: iter([held[:3], held[3:]]))

    monkeypatch.setattr(feishu_module.requests, "post", post)
    monkeypatch.setattr(feishu_module.requests, "get", get)
    return fake


def _received(*attachments, kind="file"):
    Inbox("lark").deliver(Message(id="om_1", chat="oc_a", sender="on_x", text=f"[{kind}]", kind=kind,
                                  attachments=list(attachments) or None, at="2026-09-02T10:00:00Z"))


def _download(*args):
    return CliRunner().invoke(app, ["lark", "download", "om_1", *args])


def test_a_received_file_is_saved_and_its_path_printed(lark, tmp_path):
    _received({"type": "file", "key": "file_a", "name": "receipts.zip"})
    lark.files["file_a"] = b"zip bytes"
    result = _download()
    assert result.exit_code == 0, result.output
    saved = tmp_path / "inbox" / "lark" / "media" / "om_1-receipts.zip"
    assert result.stdout.strip() == str(saved)
    assert saved.read_bytes() == b"zip bytes"
    assert lark.asked == ["om_1/resources/file_a?type=file"]


def test_a_picture_has_no_name_and_gets_its_ending_from_lark(lark, tmp_path):
    _received({"type": "image", "key": "img_v3_abcdefgh"}, kind="image")
    lark.files["img_v3_abcdefgh"], lark.content_type = b"picture", "image/png"
    result = _download("--to", str(tmp_path / "out"))
    assert result.exit_code == 0, result.output
    assert (tmp_path / "out" / "om_1-abcdefgh.png").read_bytes() == b"picture"
    assert lark.asked == ["om_1/resources/img_v3_abcdefgh?type=image"]


def test_the_senders_file_name_cannot_choose_the_folder(lark, tmp_path):
    _received({"type": "file", "key": "file_a", "name": "../../.zshrc"})
    lark.files["file_a"] = b"alias"
    assert _download("--to", str(tmp_path / "out")).exit_code == 0
    assert [path.name for path in (tmp_path / "out").iterdir()] == ["om_1-.._.._.zshrc"]


def test_one_refused_file_does_not_cost_the_others(lark, tmp_path):
    _received({"type": "file", "key": "big", "name": "film.mov"}, {"type": "file", "key": "small", "name": "notes.txt"},
              {"type": "folder", "key": "dir", "name": "all"}, kind="post")
    lark.files = {"big": {"code": 234037, "msg": "Downloaded file size exceeds limit."}, "small": b"notes"}
    result = _download("--to", str(tmp_path / "out"))
    assert result.exit_code == 1
    assert "om_1-notes.txt" in result.stdout and "100 MB" in result.output
    assert [path.name for path in (tmp_path / "out").iterdir()] == ["om_1-notes.txt"]


def test_an_expired_token_is_renewed_once(lark, tmp_path):
    _received({"type": "file", "key": "file_a", "name": "a.txt"})
    lark.files["file_a"] = [{"code": 99991663, "msg": "token expired"}, b"text"]
    assert _download("--to", str(tmp_path / "out")).exit_code == 0
    assert lark.tokens == 2


def test_a_missing_scope_prints_the_link_that_grants_it(lark):
    _received({"type": "file", "key": "file_a", "name": "a.txt"})
    lark.files["file_a"] = {"code": 99991672, "msg": "Access denied"}
    result = _download()
    assert result.exit_code == 1
    assert "im:message:readonly" in result.output and "https://open.larksuite.com/page/launcher" in result.output


def test_a_message_without_a_file_or_an_unknown_id_says_where_to_look(lark):
    _received(kind="text")
    for result in (_download(), CliRunner().invoke(app, ["lark", "download", "om_none"])):
        assert result.exit_code == 1
        assert "Next: co lark log" in result.output
    assert lark.asked == []
