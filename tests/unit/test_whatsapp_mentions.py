"""@mention people in a WhatsApp group so their phones notify them (#1862).

`@61411111111` typed into the text is not a mention: WhatsApp notifies a
person only when their id is in the message's contextInfo.mentionedJID, and
the Markdown translation or a LID number can leave the text with nothing the
SDK recognises. So the ids travel beside the text and go out as mentions.
"""

from types import SimpleNamespace

import pytest

from connectonion.cli.commands import listen_commands
from connectonion.inbox import whatsapp as wa


class SendingClient:
    def __init__(self):
        self.sent = []
        self.replied = []

    def send_message(self, to, body, **tags):
        self.sent.append((to, body, tags))
        return SimpleNamespace(ID="3EB0MENTION")

    def build_reply_message(self, text, quoted, **tags):
        self.replied.append((text, quoted, tags))
        return ("reply", text)


def provider_with(client):
    box = wa.WhatsApp.__new__(wa.WhatsApp)
    box._client = client
    return box


@pytest.fixture(autouse=True)
def no_sdk_needed(monkeypatch):
    monkeypatch.setattr(wa, "_build_jid", lambda chat: chat)


def test_mentions_go_out_as_mentions_not_only_as_text():
    client = SendingClient()
    box = provider_with(client)

    sent = box._perform({"chat": "120363001@g.us", "text": "@61411111111 can you check?",
                         "mentions": ["61411111111@s.whatsapp.net"]})

    assert sent == "3EB0MENTION"
    to, body, tags = client.sent[0]
    assert to == "120363001@g.us" and body == "@61411111111 can you check?"
    assert tags == {"ghost_mentions": "@61411111111", "mentions_are_lids": False}


def test_lid_mentions_are_marked_as_lids():
    client = SendingClient()
    provider_with(client)._send_now("120363001@g.us", "hi", mentions=["99887766@lid"])
    assert client.sent[0][2] == {"ghost_mentions": "@99887766", "mentions_are_lids": True}


def test_a_number_and_a_lid_together_are_refused_rather_than_half_notified():
    with pytest.raises(RuntimeError, match="two messages"):
        provider_with(SendingClient())._send_now(
            "120363001@g.us", "hi", mentions=["61411111111@s.whatsapp.net", "99887766@lid"])


def test_a_reply_carries_the_mentions_on_the_quoted_message(monkeypatch):
    client = SendingClient()
    box = provider_with(client)
    monkeypatch.setattr(box, "_quoted", lambda message_id: "QUOTED")

    box._send_now("120363001@g.us", "on it", reply_to="ABC", mentions=["61411111111@s.whatsapp.net"])

    assert client.replied[0][2] == {"ghost_mentions": "@61411111111", "mentions_are_lids": False}
    assert client.sent[0][2] == {}          # the tags already sit in the built reply


def test_the_text_shows_who_is_mentioned():
    assert wa.with_mentions("can you check?", ["61411111111@s.whatsapp.net"]) == \
        "@61411111111 can you check?"
    assert wa.with_mentions("@61411111111 can you check?", ["61411111111@s.whatsapp.net"]) == \
        "@61411111111 can you check?"


def test_send_queues_the_ids_beside_the_text(monkeypatch, tmp_path):
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path / "inbox"))
    box = provider_with(None)
    box.name = "whatsapp"
    queued = []
    monkeypatch.setattr(box, "_listener_handles", lambda what, since: None)
    monkeypatch.setattr(box, "_queue", lambda payload: queued.append(payload) or "ID1")

    assert box.send("120363001@g.us", "can you check?", plain=True,
                    mentions=["61411111111@s.whatsapp.net"]) == "ID1"
    assert queued == [{"chat": "120363001@g.us", "text": "@61411111111 can you check?",
                       "reply_to": None, "phone": "", "mentions": ["61411111111@s.whatsapp.net"]}]


def test_a_picture_with_a_mention_is_refused_before_anything_is_sent(monkeypatch, tmp_path):
    box = provider_with(None)
    picture = tmp_path / "a.png"
    picture.write_bytes(b"\x89PNG\r\n\x1a\n")
    monkeypatch.setattr(box, "_queue", lambda payload: pytest.fail("nothing may be sent"))
    with pytest.raises(RuntimeError, match="nothing was sent"):
        box.send("120363001@g.us", "look", image=str(picture), mentions=["61411111111@s.whatsapp.net"])


def test_a_group_cannot_be_mentioned(monkeypatch):
    box = provider_with(None)
    monkeypatch.setattr(box, "resolve_chat", lambda target: ("120363003@g.us", ""))
    with pytest.raises(ValueError, match="not a person"):
        box.mention_ids(["Family"])


def test_a_provider_without_mentions_refuses_and_sends_nothing():
    class Mail:
        pass

    with pytest.raises(SystemExit) as exit_:
        listen_commands._mentions(Mail(), "gmail", ["someone"])
    assert exit_.value.code == 1


def test_no_mention_adds_nothing():
    assert listen_commands._mentions(object(), "gmail", None) == {}
