"""Voice notes become text when the listener runs with --transcribe (#1861)."""

import sys
import types

import pytest

from connectonion.inbox import whatsapp as wa
from connectonion.inbox.store import Inbox, Message


@pytest.fixture
def inbox(tmp_path, monkeypatch):
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path / "inbox"))
    return Inbox("whatsapp")


def voice_note(tmp_path, **media):
    path = tmp_path / "note.ogg"
    path.write_bytes(b"OggS")
    return Message(id="3EB0VOICE", chat="61411111111@s.whatsapp.net", sender="61411111111",
                   text="", at="2026-12-18T03:00:00Z", kind="audio",
                   media={"path": str(path), "mime": "audio/ogg", "size": 4, **media})


def with_model(monkeypatch, answer):
    module = types.ModuleType("connectonion.transcribe")

    def transcribe(path, *args, **kwargs):
        if isinstance(answer, Exception):
            raise answer
        return answer
    module.transcribe = transcribe
    monkeypatch.setitem(sys.modules, "connectonion.transcribe", module)


def test_the_words_go_in_text_and_say_they_were_spoken(inbox, tmp_path, monkeypatch):
    with_model(monkeypatch, "  Can you send the quote today?  ")
    message = voice_note(tmp_path)

    wa.WhatsApp.__new__(wa.WhatsApp).transcribe_voice(inbox, message)

    assert message.text == "Can you send the quote today?"
    assert message.to_dict()["transcribed"] is True
    assert Message.from_dict(message.to_dict()).transcribed is True


def test_a_failure_leaves_the_note_as_it_was_and_says_why(inbox, tmp_path, monkeypatch):
    with_model(monkeypatch, RuntimeError("no credits"))
    message = voice_note(tmp_path)

    wa.WhatsApp.__new__(wa.WhatsApp).transcribe_voice(inbox, message)

    assert message.text == "" and not message.transcribed
    assert "no credits" in message.media["transcript_error"]
    assert "transcribed" not in message.to_dict()


def test_only_a_fetched_voice_note_is_sent_to_the_model(inbox, tmp_path, monkeypatch):
    with_model(monkeypatch, AssertionError("the model must not be called"))
    box = wa.WhatsApp.__new__(wa.WhatsApp)

    photo = voice_note(tmp_path)
    photo.kind = "image"
    box.transcribe_voice(inbox, photo)
    unfetched = voice_note(tmp_path)
    unfetched.media = {"error": "download failed"}
    box.transcribe_voice(inbox, unfetched)

    assert photo.text == "" and "transcript_error" not in photo.media
    assert unfetched.media == {"error": "download failed"}


def test_the_flag_survives_a_restart(inbox):
    inbox.record_listener("1.9.9a1", ["--raw", "--transcribe", "--bogus"])
    assert inbox.listener_flags() == ["--raw", "--transcribe"]
