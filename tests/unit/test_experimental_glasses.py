"""`co glasses` (#4348), offline: an invented address, and requests as the small phone app sends them."""

import base64
import json
import os
import stat
import sys
import threading
import time

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app
from connectonion.inbox import Inbox
from connectonion.inbox.glasses import Glasses
from connectonion.inbox.speaker_signature import Refused

runner = CliRunner()
AT_HOME, KEY = "http://192.168.1.20:8767", "3441711b-3c2b-40fb-be8d-5877d816b6ce"
JPEG = b"\xff\xd8\xff\xe0 a fridge"


@pytest.fixture
def folder(monkeypatch, tmp_path):
    """A paired app. Its folder is what a person would load on the phone."""
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path / "inbox"))
    monkeypatch.setattr(Glasses, "patience", 0.2)
    pair(tmp_path / "app")
    return tmp_path / "app"


def pair(folder, address=AT_HOME, goes_to="my agent, which asks a model"):
    result = runner.invoke(app, ["glasses", "pair", "--address", address, "--goes-to", goes_to, "--output", str(folder)])
    if result.exception:
        assert isinstance(result.exception, ExperimentError), result.output
        return str(result.exception)
    return json.loads(result.stdout)


def ask(token=None, **request):
    body = json.dumps({"id": KEY, **request}).encode()
    return Glasses().answer(Inbox("glasses"), {"Authorization": f"Bearer {token or Glasses().paired()['token']}"}, body)["say"]


def photo(data=JPEG):
    return base64.b64encode(data).decode()


def test_a_question_and_a_photo_arrive_as_one_message(folder):
    assert ask(question="what can I cook?", photo=photo()) is None
    message = Inbox("glasses").receive(timeout=0)
    assert (message.text, message.kind, message.sender) == ("what can I cook?", "image", "near-the-glasses")
    assert open(message.media["path"], "rb").read() == JPEG and message.media["size"] == len(JPEG)
    assert "do not identify them" in message.event["note"]


def test_the_photo_is_deleted_when_the_answer_is_given(folder):
    ask(question="what can I cook?", photo=photo())
    path = Inbox("glasses").receive(timeout=0).media["path"]
    Glasses().send("home", "A **frittata**.", reply_to=KEY)
    assert os.path.exists(path)
    assert ask() == "A frittata."
    assert not os.path.exists(path)


def test_an_answer_that_comes_while_the_phone_waits_is_given_at_once(folder, monkeypatch):
    monkeypatch.setattr(Glasses, "patience", 20)

    def reply():
        message = Inbox("glasses").receive(timeout=10)
        Glasses().send(message.chat, "Soup.", reply_to=message.id)

    helper = threading.Thread(target=reply)
    helper.start()
    assert ask(question="what can I cook?") == "Soup."
    helper.join()


def test_asking_again_for_the_answer_makes_no_second_question(folder):
    ask(question="what is this?")
    ask()
    ask(question="what is this?")
    assert Inbox("glasses").receive(timeout=0) and Inbox("glasses").receive(timeout=0) is None


def test_a_question_without_a_photo_is_plain_text(folder):
    ask(question="what time is it?")
    message = Inbox("glasses").receive(timeout=0)
    assert (message.kind, message.media) == ("text", None)


def test_a_photo_nobody_answered_goes_after_a_day(folder, tmp_path):
    ask(question="what is this?", photo=photo())
    old = Inbox("glasses").receive(timeout=0).media["path"]
    os.utime(old, (time.time() - 90000,) * 2)
    ask(id="00000000-0000-4000-8000-000000000000", question="and this?", photo=photo())
    assert not os.path.exists(old) and len(list((tmp_path / "inbox/glasses/photos").iterdir())) == 1


@pytest.mark.parametrize("request_", [
    {"token": "wrong", "question": "x"}, {"id": "../../escape", "question": "x"}, {"id": None}, {"question": ["x"]},
    {"question": "x", "photo": "not base64!"}, {"question": "x", "photo": photo(b"#!/bin/sh")}])
def test_what_the_paired_app_would_not_send_is_refused_and_leaves_nothing(folder, tmp_path, request_):
    with pytest.raises(Refused):
        ask(**request_)
    assert Inbox("glasses").receive(timeout=0) is None and not (tmp_path / "inbox/glasses/photos").exists()


def test_pairing_again_locks_the_old_app_out(folder, tmp_path):
    old = Glasses().paired()["token"]
    pair(tmp_path / "second")
    with pytest.raises(Refused, match="secret"):
        ask(token=old)


def test_the_app_knows_the_address_the_secret_and_who_gets_the_picture(folder):
    settings = (folder / "settings.js").read_text(encoding="utf-8")
    assert AT_HOME in settings and Glasses().paired()["token"] in settings and "my agent, which asks a model" in settings
    assert {"ask.js", "index.js", "build.ts", "miniapp.json", "package.json"} <= {one.name for one in folder.iterdir()}
    manifest = json.loads((folder / "miniapp.json").read_text(encoding="utf-8"))
    assert [one["type"] for one in manifest["permissions"]] == ["MICROPHONE", "CAMERA"]


def test_the_secret_is_neither_printed_nor_readable_for_others(tmp_path, monkeypatch):
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path / "inbox"))
    said = pair(tmp_path / "app")
    assert Glasses().paired()["token"] not in json.dumps(said)
    if sys.platform != "win32":
        assert stat.S_IMODE((tmp_path / "inbox/glasses/paired.json").stat().st_mode) == 0o600


@pytest.mark.parametrize("address", ["http://8.8.8.8:8767", "http://192.168.1.20", "http://localhost:8767", "http://127.0.0.1:8767",
                                     "http://0.0.0.0:8767", "ftp://192.168.1.20:8767", "https://user:pass@example.com", "nonsense"])
def test_an_address_the_phone_cannot_use_or_that_is_open_to_all_is_refused(tmp_path, monkeypatch, address):
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path / "inbox"))
    assert "--address takes" in pair(tmp_path / "app", address=address)
    assert not (tmp_path / "app").exists() and not (tmp_path / "inbox").exists()


def test_the_listener_is_open_to_the_network_only_with_a_home_address(tmp_path, monkeypatch, folder):
    assert (Glasses().host, Glasses().setting("PORT")) == ("192.168.1.20", "8767")
    pair(tmp_path / "public", address="https://agent.example.com/glasses")
    assert (Glasses().host, Glasses().setting("PORT")) == ("127.0.0.1", "")


def test_pairing_overwrites_no_folder(folder):
    assert "exists already" in pair(folder)


def test_without_pairing_the_next_step_is_named(tmp_path, monkeypatch):
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path))
    assert Glasses().missing() == ["No glasses are paired. Next: co glasses pair --help"]


def test_an_answer_with_nothing_to_say_is_refused(folder):
    ask(question="what is this?")
    with pytest.raises(RuntimeError, match="plain words"):
        Glasses().send("home", "https://example.com", reply_to=KEY)
