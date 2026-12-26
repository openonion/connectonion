"""Unit tests for the WhatsApp inbox provider.

LLM-Note: Tests for connectonion.inbox.whatsapp

What it tests:
- A MessageEv becomes the seven-field Message; a group @mention is told from a group message that is not for us
- Our own messages, echoed back over the same socket, are not delivered to ourselves
- check() names the missing extra, the unlinked device and a stale protocol snapshot, without a WhatsApp account
- missing() stays empty so the first `co whatsapp listen` is not told to run `co whatsapp listen`
- send() hands the text to the listener through the outbox spool, returns its id, surfaces its error, and says what to start when nobody answers

Components under test:
- Module: connectonion/inbox/whatsapp.py
"""

import json
import sys
import threading
import time
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from connectonion.inbox import ANSWERING, PROVIDERS, SEEN, ListenerStopped, provider
from connectonion.inbox.store import Inbox, Message
from connectonion.inbox.whatsapp import GROUP_SERVER, USER_SERVER, WhatsApp, _context_info

OWN = "12025550100"
# The same account's LID. WhatsApp is migrating accounts to LID addressing, and
# a LID shares no digits with the phone number it belongs to — which is the
# whole reason matching one of them is not matching the account.
OWN_LID = "132754033377342"
PEER = "447700900123"
LID_SERVER = "lid"


@pytest.fixture(autouse=True)
def inbox_home(tmp_path, monkeypatch):
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path / "inbox"))
    monkeypatch.delenv("WHATSAPP_SESSION", raising=False)


@pytest.fixture
def sdk(monkeypatch):
    """A neonize stand-in. The real one is a 21MB compiled Go library behind an
    optional extra, so CI does not have it and these tests do not need it."""
    package = ModuleType("neonize")
    package.__file__ = "/nonexistent/neonize/__init__.py"
    utils = ModuleType("neonize.utils")
    message_utils = ModuleType("neonize.utils.message")
    message_utils.extract_text = lambda message: getattr(message, "text", "")
    jid_utils = ModuleType("neonize.utils.jid")
    jid_utils.build_jid = lambda user, server: SimpleNamespace(User=user, Server=server)
    # The protobuf types `_quoted` rebuilds a quoted message from. Only the
    # fields it sets are modelled; `test_a_quote_built_from_the_record_is_one_the
    # _sdk_accepts` runs the same code against the real ones, because a stand-in
    # agreeing with us proves nothing on its own.
    proto = ModuleType("neonize.proto")
    events = ModuleType("neonize.proto.Neonize_pb2")
    events.Message = lambda Info=None, Message=None: SimpleNamespace(Info=Info, Message=Message)
    events.MessageInfo = lambda ID="", MessageSource=None: SimpleNamespace(ID=ID, MessageSource=MessageSource)
    events.MessageSource = lambda Chat=None, Sender=None, IsGroup=False: SimpleNamespace(
        Chat=Chat, Sender=Sender, IsGroup=IsGroup)
    wa = ModuleType("neonize.proto.waE2E")
    e2e = ModuleType("neonize.proto.waE2E.WAWebProtobufsE2E_pb2")
    e2e.Message = lambda conversation="": SimpleNamespace(conversation=conversation)
    proto.Neonize_pb2 = events
    proto.waE2E = wa
    wa.WAWebProtobufsE2E_pb2 = e2e
    package.proto = proto
    # The connection's own events. Production imports these names from
    # neonize.events and registers handlers keyed on the class object, so the
    # sentinels here are the same objects a test fires — which is the whole
    # reason a stand-in can exercise the listener at all.
    connection = ModuleType("neonize.events")
    for name in ("ConnectedEv", "ConnectFailureEv", "DisconnectedEv", "GroupInfoEv",
                 "JoinedGroupEv", "KeepAliveRestoredEv", "KeepAliveTimeoutEv",
                 "LoggedOutEv", "MessageEv", "PairStatusEv", "StreamReplacedEv",
                 "TemporaryBanEv", "UndecryptableMessageEv", "ClientOutdatedEv"):
        setattr(connection, name, type(name, (), {}))
    client_module = ModuleType("neonize.client")
    client_module.NewClient = lambda path: None      # each test replaces this
    package.events = connection
    package.client = client_module
    for name, module in [
        ("neonize", package), ("neonize.utils", utils),
        ("neonize.utils.message", message_utils), ("neonize.utils.jid", jid_utils),
        ("neonize.proto", proto), ("neonize.proto.Neonize_pb2", events),
        ("neonize.proto.waE2E", wa), ("neonize.proto.waE2E.WAWebProtobufsE2E_pb2", e2e),
        ("neonize.events", connection), ("neonize.client", client_module),
    ]:
        monkeypatch.setitem(sys.modules, name, module)
    return package


def jid(user, server=USER_SERVER, device=7):
    """A JID as the SDK hands it over, device part and all."""
    return SimpleNamespace(User=user, Server=server, Device=device)


def context(mentioned=(), participant="", name="extendedTextMessage"):
    # `name` is the protobuf field name, which is what says whether this is
    # text, an image or a reaction — the fake carries it because the real
    # descriptor does.
    descriptor = SimpleNamespace(name=name, label=1, LABEL_REPEATED=3, type=11, TYPE_MESSAGE=11)
    info = SimpleNamespace(mentionedJID=list(mentioned), participant=participant)
    variant = SimpleNamespace(contextInfo=info, HasField=lambda field: True)
    return descriptor, variant


def event(*, text="ship it", group=True, from_me=False, mentioned=(), participant="", message_id="3EB0A1"):
    descriptor, variant = context(mentioned, participant)
    message = SimpleNamespace(text=text, ListFields=lambda: [(descriptor, variant)])
    chat = jid("1203630000000", GROUP_SERVER) if group else jid(PEER)
    return SimpleNamespace(
        Info=SimpleNamespace(
            ID=message_id,
            Timestamp=SimpleNamespace(seconds=1756808267),
            MessageSource=SimpleNamespace(Chat=chat, Sender=jid(PEER), IsFromMe=from_me, IsGroup=group),
        ),
        Message=message,
    )


def linked(bot, *, ids=(OWN,)):
    """A connected bot, and the ids the account answers to.

    Default is the phone number alone — what a pre-LID account looks like — so
    the migrated case has to say so explicitly and cannot pass by accident."""
    bot._own_user = OWN
    bot._own_ids = frozenset(ids)
    return bot


# ---- inbound ---------------------------------------------------------------

def test_a_group_mention_becomes_a_message_addressed_to_us(sdk):
    bot = linked(WhatsApp())

    message = bot.to_message(event(text=f"@{OWN} ship it", mentioned=[f"{OWN}@{USER_SERVER}"]))

    assert message.to_dict() == {
        "id": "3EB0A1", "chat": f"1203630000000@{GROUP_SERVER}", "thread": None,
        "sender": f"{PEER}@{USER_SERVER}", "sender_name": "", "text": f"@{OWN} ship it",
        "kind": "text", "quoted": None, "mentioned": True, "at": "2025-09-02T10:17:47Z",
    }


def test_a_group_message_for_someone_else_is_recorded_but_not_addressed_to_us(sdk):
    bot = linked(WhatsApp())

    message = bot.to_message(event(text="@447700900999 ship it", mentioned=[f"447700900999@{USER_SERVER}"]))

    assert message.mentioned is False
    assert message.text == "@447700900999 ship it"


def test_a_reply_to_something_we_said_counts_as_addressing_us(sdk):
    bot = linked(WhatsApp())

    assert bot.to_message(event(participant=f"{OWN}@{USER_SERVER}")).mentioned is True


def test_our_number_written_into_the_text_counts_too(sdk):
    bot = linked(WhatsApp())

    assert bot.to_message(event(text=f"ask @{OWN} about it")).mentioned is True


def test_a_direct_message_is_addressed_to_us_by_existing(sdk):
    bot = linked(WhatsApp())

    message = bot.to_message(event(group=False))

    assert message.mentioned is True
    assert message.chat == f"{PEER}@{USER_SERVER}"


def test_before_the_connection_is_up_nothing_in_a_group_counts_as_addressed(sdk):
    # A group channel with mention_only stays quiet rather than answering
    # every message in it, which is the failure that costs nothing.
    assert WhatsApp().to_message(event(mentioned=[f"{OWN}@{USER_SERVER}"])).mentioned is False


def test_our_own_message_echoed_back_is_not_delivered_to_ourselves(sdk):
    assert linked(WhatsApp()).to_message(event(from_me=True)) is None


def test_the_same_person_from_two_phones_is_one_sender(sdk):
    # Keyed on the raw JID, `…:7@…` and `…:12@…` are two senders and a group
    # conversation splits in two.
    bot = linked(WhatsApp())
    phone, laptop = event(message_id="A"), event(message_id="B")
    phone.Info.MessageSource.Sender = jid(PEER, device=7)
    laptop.Info.MessageSource.Sender = jid(PEER, device=12)

    assert bot.to_message(phone).sender == bot.to_message(laptop).sender == f"{PEER}@{USER_SERVER}"


def test_a_message_with_no_context_info_is_still_read(sdk):
    bot = linked(WhatsApp())
    bare = SimpleNamespace(text="plain", ListFields=lambda: [])
    raw = event()
    raw.Message = bare

    assert bot.to_message(raw).text == "plain"


def test_a_mention_is_read_from_a_descriptor_shaped_like_protobuf_7(sdk):
    # protobuf 7 removed FieldDescriptor.label; is_repeated is what is left. The
    # fake above carries `label`, which is why these tests stayed green while a
    # real install on protobuf 7 dropped every message as "event not understood".
    bot = linked(WhatsApp())
    raw = event(text=f"@{OWN} ship it", mentioned=[f"{OWN}@{USER_SERVER}"])
    (_, variant), = raw.Message.ListFields()
    modern = SimpleNamespace(is_repeated=False, type=11, TYPE_MESSAGE=11)
    raw.Message.ListFields = lambda: [(modern, variant)]

    assert bot.to_message(raw).mentioned is True


def test_real_protobuf_descriptors_are_read_on_whichever_major_version_is_installed():
    # No neonize needed: protobuf itself is a core dependency. A message with a
    # singular message field and a repeated field walks both branches.
    from google.protobuf import descriptor_pb2

    message = descriptor_pb2.FileDescriptorProto(name="x.proto", dependency=["y.proto"])
    message.options.java_package = "x"

    assert _context_info(message) is None


def test_an_at_mention_of_our_lid_is_addressed_to_us(sdk):
    # The exact shape from the 1.8.6 acceptance: WhatsApp had migrated the bot
    # number to LID addressing, so the @mention the owner typed arrived as the
    # account's LID. Matching only the phone number made it `mentioned: False`
    # and the bot sat silent in the group while being addressed.
    bot = linked(WhatsApp(), ids=(OWN, OWN_LID))

    message = bot.to_message(event(text=f"@{OWN_LID} 测试",
                                   mentioned=[f"{OWN_LID}@{LID_SERVER}"]))

    assert message.mentioned is True


def test_someone_elses_lid_is_not_us(sdk):
    bot = linked(WhatsApp(), ids=(OWN, OWN_LID))

    assert bot.to_message(event(text="@999888777666 ship it",
                                mentioned=[f"999888777666@{LID_SERVER}"])).mentioned is False


def test_a_reply_to_something_we_said_under_our_lid_counts(sdk):
    bot = linked(WhatsApp(), ids=(OWN, OWN_LID))

    assert bot.to_message(event(participant=f"{OWN_LID}@{LID_SERVER}")).mentioned is True


def test_the_phone_number_still_addresses_a_migrated_account(sdk):
    # Both ids stay live: groups migrate at different times, and older ones
    # still carry the number.
    bot = linked(WhatsApp(), ids=(OWN, OWN_LID))

    assert bot.to_message(event(text=f"@{OWN} ship it",
                                mentioned=[f"{OWN}@{USER_SERVER}"])).mentioned is True


def test_the_identity_read_at_connect_carries_both_the_number_and_the_lid():
    # `Device` has carried both fields all along; only JID was being read.
    device = SimpleNamespace(
        JID=SimpleNamespace(User=OWN, Server=USER_SERVER, Device=2),
        LID=SimpleNamespace(User=OWN_LID, Server=LID_SERVER, Device=2),
    )

    phone, ids = WhatsApp._read_identity(SimpleNamespace(get_me=lambda: device))

    assert phone == OWN
    assert ids == frozenset({OWN, OWN_LID})


def test_an_account_with_no_lid_yet_is_still_itself():
    device = SimpleNamespace(
        JID=SimpleNamespace(User=OWN, Server=USER_SERVER, Device=2),
        LID=SimpleNamespace(User="", Server="", Device=0),
    )

    phone, ids = WhatsApp._read_identity(SimpleNamespace(get_me=lambda: device))

    assert phone == OWN
    assert ids == frozenset({OWN})


def reply_to(participant, *, quoted_text="the price sheet is wrong", text="fix this",
             stanza="3EB0QUOTED", quoted_kind="extendedTextMessage"):
    """A group message that quotes an earlier one, the way WhatsApp sends it."""
    quoted_descriptor = SimpleNamespace(name=quoted_kind, label=1, LABEL_REPEATED=3,
                                        type=11, TYPE_MESSAGE=11)
    quoted_body = SimpleNamespace(text=quoted_text,
                                  ListFields=lambda: [(quoted_descriptor, SimpleNamespace())])
    info = SimpleNamespace(mentionedJID=[], participant=participant,
                           stanzaID=stanza, quotedMessage=quoted_body)
    descriptor = SimpleNamespace(name="extendedTextMessage", label=1, LABEL_REPEATED=3,
                                 type=11, TYPE_MESSAGE=11)
    value = SimpleNamespace(contextInfo=info, HasField=lambda field: True)
    raw = event(text=text)
    raw.Message = SimpleNamespace(text=text, ListFields=lambda: [(descriptor, value)])
    return raw


def test_a_reply_carries_what_it_replied_to(sdk):
    # Someone quotes a line and writes "fix this". Without the quote the record
    # is the two new words and no trace of what "this" was, so a consumer can
    # neither answer it nor tell it was addressed.
    bot = linked(WhatsApp(), ids=(OWN, OWN_LID))

    message = bot.to_message(reply_to(f"{OWN_LID}@{LID_SERVER}"))

    assert message.quoted == {
        "id": "3EB0QUOTED",
        "sender": f"{OWN_LID}@{LID_SERVER}",
        "text": "the price sheet is wrong",
        "kind": "text",
        "from_me": True,
    }


def test_replying_to_us_and_replying_to_someone_else_are_different_events(sdk):
    # The distinction the whole field exists for: a trigger policy of
    # "direct message, @mention, or reply to us" cannot be implemented without
    # separating these two.
    bot = linked(WhatsApp(), ids=(OWN, OWN_LID))

    to_us = bot.to_message(reply_to(f"{OWN_LID}@{LID_SERVER}"))
    to_someone_else = bot.to_message(reply_to(f"{PEER}@{USER_SERVER}"))

    assert (to_us.quoted["from_me"], to_us.mentioned) == (True, True)
    assert (to_someone_else.quoted["from_me"], to_someone_else.mentioned) == (False, False)


def test_a_reply_to_us_by_phone_number_counts_too(sdk):
    # Groups migrate to LID at different times; the older ones still quote by
    # number, and both are us.
    bot = linked(WhatsApp(), ids=(OWN, OWN_LID))

    assert bot.to_message(reply_to(f"{OWN}@{USER_SERVER}")).quoted["from_me"] is True


def test_the_record_and_the_gate_cannot_disagree(sdk):
    # `mentioned` reads the same from_me the record carries, rather than
    # recomputing it. Two copies of "was this addressed to us" can drift, and
    # when they do a `mentioned: false` on a reply is impossible to argue with
    # in either direction.
    bot = linked(WhatsApp(), ids=(OWN, OWN_LID))

    for participant in (f"{OWN_LID}@{LID_SERVER}", f"{PEER}@{USER_SERVER}"):
        message = bot.to_message(reply_to(participant))
        assert message.mentioned == message.quoted["from_me"]


def test_a_quoted_photo_says_it_was_a_photo(sdk):
    bot = linked(WhatsApp(), ids=(OWN, OWN_LID))

    quoted = bot.to_message(reply_to(f"{PEER}@{USER_SERVER}", quoted_kind="imageMessage",
                                     quoted_text="")).quoted

    assert quoted["kind"] == "image" and quoted["text"] == ""


def test_a_message_that_is_not_a_reply_has_no_quote(sdk):
    bot = linked(WhatsApp(), ids=(OWN, OWN_LID))

    assert bot.to_message(event(text="just talking")).quoted is None


def test_a_context_with_no_stanza_id_is_not_a_quote_but_still_reaches_us(sdk):
    # A reply always carries a stanzaID in practice. If one ever does not, the
    # reference is not worth carrying — and the message must still be seen as
    # addressed to us rather than silently downgraded because a field was
    # missing.
    bot = linked(WhatsApp(), ids=(OWN, OWN_LID))
    raw = reply_to(f"{OWN_LID}@{LID_SERVER}", stanza="")

    message = bot.to_message(raw)

    assert message.quoted is None
    assert message.mentioned is True


def test_a_quote_survives_the_queue_file(sdk):
    inbox = Inbox("whatsapp")
    reference = {"id": "3EB0Q", "sender": "x@s.whatsapp.net", "text": "earlier",
                 "kind": "text", "from_me": True}
    inbox.deliver(Message(id="A1", chat=f"1203630000000@{GROUP_SERVER}", sender=PEER,
                          text="fix this", kind="text", quoted=reference,
                          mentioned=True, at="2026-09-18T00:00:00Z", thread=None))

    assert [m.quoted for m in inbox.list_messages()] == [reference]


def test_a_record_written_before_quotes_existed_has_none():
    assert Message.from_dict({"id": "A1", "chat": "c", "text": "hi"}).quoted is None


def variant(name, text=""):
    """An event carrying one named message variant, the way the SDK hands it over."""
    raw = event(text=text)
    descriptor = SimpleNamespace(name=name, label=1, LABEL_REPEATED=3, type=11, TYPE_MESSAGE=11)
    value = SimpleNamespace(contextInfo=SimpleNamespace(mentionedJID=[], participant=""),
                            HasField=lambda field: True)
    raw.Message = SimpleNamespace(text=text, ListFields=lambda: [(descriptor, value)])
    return raw


def test_a_photo_is_not_the_same_input_as_an_empty_message(sdk):
    # Both arrive with no text. Without a kind beside it a consumer can neither
    # say "I can't read images yet" nor correctly ignore it, because it cannot
    # tell which one happened.
    bot = linked(WhatsApp(), ids=(OWN, OWN_LID))

    photo = bot.to_message(variant("imageMessage"))
    nothing = bot.to_message(variant("conversation"))

    assert (photo.kind, photo.text) == ("image", "")
    assert (nothing.kind, nothing.text) == ("text", "")


@pytest.mark.parametrize("field,kind", [
    ("conversation", "text"), ("extendedTextMessage", "text"),
    ("imageMessage", "image"), ("videoMessage", "video"), ("ptvMessage", "video"),
    ("audioMessage", "audio"), ("documentMessage", "document"),
    ("stickerMessage", "sticker"), ("locationMessage", "location"),
    ("contactMessage", "contact"), ("reactionMessage", "reaction"),
])
def test_each_variant_is_named_in_words_a_person_would_use(sdk, field, kind):
    assert linked(WhatsApp(), ids=(OWN,)).to_message(variant(field)).kind == kind


def test_a_variant_we_have_never_seen_still_arrives_as_something(sdk):
    # WhatsApp has 107 of these and adds more. An unknown one keeps the
    # protobuf's own name rather than being flattened into "text".
    assert linked(WhatsApp(), ids=(OWN,)).to_message(variant("pollCreationMessageV9")).kind \
        == "pollcreationv9"


def test_a_reaction_is_recorded_but_never_addressed_to_us(sdk):
    # Reactions come back over the same socket, including the ones this bot puts
    # on its own queue. They are worth having in the log and are not questions.
    bot = linked(WhatsApp(), ids=(OWN, OWN_LID))

    direct = variant("reactionMessage")
    direct.Info.MessageSource.IsGroup = False

    assert bot.to_message(variant("reactionMessage")).mentioned is False
    assert bot.to_message(direct).mentioned is False    # even one-to-one


def test_a_kind_survives_the_queue_file(sdk):
    inbox = Inbox("whatsapp")
    inbox.deliver(Message(id="A1", chat=f"1203630000000@{GROUP_SERVER}", sender=PEER,
                          text="", kind="image", mentioned=True, at="2026-09-18T00:00:00Z",
                          thread=None))

    assert [m.kind for m in inbox.list_messages()] == ["image"]


def test_a_queue_file_written_before_kinds_existed_reads_as_text():
    # Upgrading with messages already in new/ must not invent a kind for them.
    assert Message.from_dict({"id": "A1", "chat": "c", "text": "hi"}).kind == "text"


def test_a_descriptor_with_no_readable_name_costs_nothing(sdk):
    # Reading an attribute a protobuf release had removed is exactly how every
    # message stopped being delivered in 1.8.6a1. A kind we cannot read is not
    # worth a message.
    bot = linked(WhatsApp(), ids=(OWN,))
    raw = event(text="still here")
    nameless = SimpleNamespace(label=1, LABEL_REPEATED=3, type=11, TYPE_MESSAGE=11)
    value = SimpleNamespace(contextInfo=SimpleNamespace(mentionedJID=[], participant=""),
                            HasField=lambda field: True)
    raw.Message = SimpleNamespace(text="still here", ListFields=lambda: [(nameless, value)])

    message = bot.to_message(raw)

    assert message.text == "still here" and message.kind == "text"


def test_real_protobuf_variants_are_named_on_the_installed_version():
    # The fakes carry the fields we chose to model. This reads the name off a
    # real descriptor, so a protobuf that renames or removes it fails here
    # rather than in somebody's group.
    from google.protobuf import descriptor_pb2
    from connectonion.inbox.whatsapp import _kind

    message = descriptor_pb2.FileDescriptorProto(name="x.proto")
    message.options.java_package = "x"          # a singular message field is set

    assert _kind(message) == "options"          # the field's own name, lowercased


def test_sending_from_an_unlinked_device_says_what_to_do(sdk):
    # whatsmeow says "the store doesn't contain a device JID" — true, and it
    # names an internal structure rather than what happened.
    bot = WhatsApp()

    def refuse(*_args, **_kwargs):
        raise RuntimeError("the store doesn't contain a device JID")

    bot._client = SimpleNamespace(send_message=refuse, build_reply_message=refuse)
    inbox = Inbox("whatsapp")
    stop, thread = drain_once(bot, inbox)
    try:
        with pytest.raises(RuntimeError) as failed:
            bot.send(f"1203630000000@{GROUP_SERVER}", "on it")
    finally:
        stop.set()
        thread.join(timeout=5)

    assert "not linked any more" in str(failed.value)
    assert "co whatsapp listen" in str(failed.value)
    assert "device JID" not in str(failed.value)


def test_a_failure_we_do_not_recognise_keeps_its_own_words(sdk):
    # Guessing a fix for an error we have not seen is how the wrong advice gets
    # written; the real message is what somebody can search for.
    bot = WhatsApp()

    def refuse(*_args, **_kwargs):
        raise RuntimeError("websocket: close 1006 (abnormal closure)")

    bot._client = SimpleNamespace(send_message=refuse, build_reply_message=refuse)
    inbox = Inbox("whatsapp")
    stop, thread = drain_once(bot, inbox)
    try:
        with pytest.raises(RuntimeError) as failed:
            bot.send(f"1203630000000@{GROUP_SERVER}", "on it")
    finally:
        stop.set()
        thread.join(timeout=5)

    assert "close 1006" in str(failed.value)


def contacts_db(path, rows=(), lid_map=()):
    """A whatsmeow contacts store, in the two tables the names actually live in."""
    import sqlite3

    db = sqlite3.connect(path)
    db.execute("create table whatsmeow_contacts (our_jid text, their_jid text, "
               "first_name text, full_name text, push_name text, business_name text, "
               "redacted_phone text)")
    db.execute("create table whatsmeow_lid_map (lid text, pn text)")
    db.executemany("insert into whatsmeow_contacts values ('me', ?, ?, ?, ?, ?, null)", rows)
    db.executemany("insert into whatsmeow_lid_map values (?, ?)", lid_map)
    db.commit()
    db.close()


def test_a_sender_arrives_with_a_name_a_person_would_recognise(sdk, tmp_path, monkeypatch):
    # `126121882435737@lid` tells nobody who spoke, and every consumer was
    # otherwise going to build the same cache.
    session = tmp_path / "session.db"
    contacts_db(session, rows=[("61493527594@s.whatsapp.net", "Eric", "Eric Fu", None, None)])
    monkeypatch.setenv("WHATSAPP_SESSION", str(session))

    assert WhatsApp().name_of("61493527594@s.whatsapp.net") == "Eric Fu"


def test_a_lid_sender_is_named_through_its_own_contact_row(sdk, tmp_path, monkeypatch):
    # Most of them have one: 857 of the 2020 rows on a real store are @lid.
    session = tmp_path / "session.db"
    contacts_db(session, rows=[("126121882435737@lid", None, None, "ellis.a", None)])
    monkeypatch.setenv("WHATSAPP_SESSION", str(session))

    assert WhatsApp().name_of("126121882435737@lid") == "ellis.a"


def test_a_lid_with_no_row_is_named_through_the_number_it_belongs_to(sdk, tmp_path, monkeypatch):
    session = tmp_path / "session.db"
    contacts_db(session,
                rows=[("61493527594@s.whatsapp.net", "Eric", "Eric Fu", None, None)],
                lid_map=[("76978749202493", "61493527594")])
    monkeypatch.setenv("WHATSAPP_SESSION", str(session))

    assert WhatsApp().name_of("76978749202493@lid") == "Eric Fu"


def test_a_stranger_has_no_name_rather_than_a_wrong_one(sdk, tmp_path, monkeypatch):
    session = tmp_path / "session.db"
    contacts_db(session)
    monkeypatch.setenv("WHATSAPP_SESSION", str(session))

    assert WhatsApp().name_of("447700900123@s.whatsapp.net") == ""


def test_a_name_lookup_never_costs_the_message(sdk, tmp_path, monkeypatch):
    # A session file that is not whatsmeow's, mid-write, or absent. The message
    # is the thing that matters; a missing name is a missing name.
    broken = tmp_path / "session.db"
    broken.write_bytes(b"not a database")
    monkeypatch.setenv("WHATSAPP_SESSION", str(broken))

    assert WhatsApp().name_of("447700900123@s.whatsapp.net") == ""
    monkeypatch.setenv("WHATSAPP_SESSION", str(tmp_path / "absent.db"))
    assert WhatsApp().name_of("447700900123@s.whatsapp.net") == ""


def test_the_full_name_wins_over_the_push_name(sdk, tmp_path, monkeypatch):
    # A push name is whatever somebody typed into their own phone; a full name
    # is what this account recorded about them.
    session = tmp_path / "session.db"
    contacts_db(session, rows=[("61434145075@s.whatsapp.net", "", "John Smith", "jsmith99", None)])
    monkeypatch.setenv("WHATSAPP_SESSION", str(session))

    assert WhatsApp().name_of("61434145075@s.whatsapp.net") == "John Smith"


def test_the_string_None_is_not_a_name(sdk, tmp_path, monkeypatch):
    # whatsmeow writes the four-character text "None" into these columns, which
    # a naive truthiness check reports as somebody's name.
    session = tmp_path / "session.db"
    contacts_db(session, rows=[("1@s.whatsapp.net", "None", "None", "Real Name", "None")])
    monkeypatch.setenv("WHATSAPP_SESSION", str(session))

    assert WhatsApp().name_of("1@s.whatsapp.net") == "Real Name"


class Socket:
    """A neonize client that hands the listener whichever events we name.

    `connect()` fires them and returns, which is what the real one does when
    the connection ends — the difference the listener has to notice is whether
    it can ever come back.
    """

    def __init__(self, *events):
        self.events, self.handlers = events, {}
        self.disconnected = False

    def event(self, kind):
        def register(handler):
            self.handlers[kind] = handler
            return handler
        return register

    def connect(self):
        for kind, payload in self.events:
            handler = self.handlers.get(kind)
            if handler:
                handler(self, payload)

    def disconnect(self):
        self.disconnected = True

    def get_me(self):
        return SimpleNamespace(JID=SimpleNamespace(User=OWN, Server=USER_SERVER, Device=1),
                               LID=SimpleNamespace(User=OWN_LID, Server=LID_SERVER, Device=1))


def listen_through(monkeypatch, inbox, *events):
    """Run the listener over a socket that fires `events`, and return the bot."""
    import neonize.events as ev

    bot = WhatsApp()
    monkeypatch.setattr("neonize.client.NewClient", lambda path: Socket(*events))
    bot.run(inbox)
    return bot


def info_event(message_id="ACX", group=True, from_me=False):
    """An event carrying only a MessageInfo — no body to read."""
    chat = jid("1203630000000", GROUP_SERVER) if group else jid(PEER)
    return SimpleNamespace(
        Info=SimpleNamespace(ID=message_id, Timestamp=SimpleNamespace(seconds=1756808267),
                             MessageSource=SimpleNamespace(Chat=chat, Sender=jid(PEER),
                                                           IsFromMe=from_me, IsGroup=group)),
        DecryptFailMode="SHOW")


def test_a_message_we_cannot_decrypt_is_recorded_rather_than_vanishing(sdk, monkeypatch):
    # The worst silence left: the message exists, we know who sent it and when,
    # and a consumer never learned it happened at all.
    import neonize.events as ev

    inbox = Inbox("whatsapp")

    listen_through(monkeypatch, inbox,
                   (ev.UndecryptableMessageEv, info_event("ACUNDEC")))

    recorded = inbox.list_messages()
    assert [m.kind for m in recorded] == ["undecryptable"]
    assert recorded[0].id == "ACUNDEC"
    assert "could not be decrypted" in recorded[0].text


def test_an_undecryptable_direct_message_is_for_us_and_a_group_one_is_not(sdk, monkeypatch):
    # Nothing in a group event says it was addressed to us, so it joins the
    # record quietly rather than waking a consumer.
    import neonize.events as ev

    inbox = Inbox("whatsapp")

    listen_through(monkeypatch, inbox,
                   (ev.UndecryptableMessageEv, info_event("ACG", group=True)),
                   (ev.UndecryptableMessageEv, info_event("ACD", group=False)))

    by_id = {m.id: m.mentioned for m in inbox.list_messages()}
    assert by_id == {"ACG": False, "ACD": True}


def test_our_own_undecryptable_echo_is_not_recorded(sdk, monkeypatch):
    import neonize.events as ev

    inbox = Inbox("whatsapp")

    listen_through(monkeypatch, inbox,
                   (ev.UndecryptableMessageEv, info_event("ACME", from_me=True)))

    assert inbox.list_messages() == []


def test_being_added_to_a_group_is_a_record_addressed_to_us(sdk, monkeypatch):
    # The report that asked for this called it the moment a consumer most wants
    # to know — it is the bot's first sight of a room, and nobody else was added.
    import neonize.events as ev

    inbox = Inbox("whatsapp")
    joined = SimpleNamespace(Reason="invite", GroupInfo=SimpleNamespace(
        JID=jid("1203630000999", GROUP_SERVER), GroupName="co185 acceptance"))

    listen_through(monkeypatch, inbox, (ev.JoinedGroupEv, joined))

    recorded = inbox.list_messages()
    assert [(m.kind, m.mentioned) for m in recorded] == [("joined", True)]
    assert "co185 acceptance" in recorded[0].text
    assert recorded[0].chat == f"1203630000999@{GROUP_SERVER}"


def test_a_group_being_renamed_is_recorded_but_wakes_nobody(sdk, monkeypatch):
    import neonize.events as ev

    inbox = Inbox("whatsapp")
    changed = SimpleNamespace(JID=jid("1203630000000", GROUP_SERVER),
                              Sender=jid(PEER), Name="new name")

    listen_through(monkeypatch, inbox, (ev.GroupInfoEv, changed))

    assert [(m.kind, m.mentioned) for m in inbox.list_messages()] == [("group-info", False)]


def test_an_edit_says_it_is_an_edit(sdk):
    # An edit arrives as a whole message with a flag on the envelope. A consumer
    # that reads it as new text answers the correction as a fresh question.
    bot = linked(WhatsApp(), ids=(OWN, OWN_LID))
    raw = event(text="the price sheet is right actually")
    raw.IsEdit = True

    assert bot.to_message(raw).kind == "edit"


def test_a_note_that_cannot_be_written_never_costs_the_connection(sdk, monkeypatch):
    # Inside an SDK callback an exception is a Go-side panic that ends the
    # listener. A record we failed to write is a log line.
    import neonize.events as ev

    inbox = Inbox("whatsapp")
    broken = SimpleNamespace(Info=None, DecryptFailMode="SHOW")

    listen_through(monkeypatch, inbox, (ev.UndecryptableMessageEv, broken))

    assert "not recorded" in (inbox.root / "log").read_text(encoding="utf-8")


def test_being_unlinked_stops_the_listener_instead_of_leaving_it_running(sdk, monkeypatch):
    # The production failure: the phone unlinks the device, the process keeps
    # its socket, prints nothing more, and receives nothing ever again — so
    # "nobody has messaged us" and "we were logged out yesterday" look the same.
    import neonize.events as ev

    inbox = Inbox("whatsapp")

    with pytest.raises(ListenerStopped) as stopped:
        listen_through(monkeypatch, inbox, (ev.LoggedOutEv, SimpleNamespace(Reason="401")))

    assert "logged out" in str(stopped.value)
    assert "co whatsapp listen" in str(stopped.value)       # names the way back
    assert "logged out" in (inbox.root / "log").read_text(encoding="utf-8")


def test_another_client_taking_the_session_stops_this_one(sdk, monkeypatch):
    # WhatsApp allows one socket per linked device, so a second listener
    # silently displaces the first.
    import neonize.events as ev

    inbox = Inbox("whatsapp")

    with pytest.raises(ListenerStopped) as stopped:
        listen_through(monkeypatch, inbox, (ev.StreamReplacedEv, SimpleNamespace()))

    assert "took this session over" in str(stopped.value)


def test_a_temporary_ban_stops_the_listener_and_says_when(sdk, monkeypatch):
    import neonize.events as ev

    inbox = Inbox("whatsapp")

    with pytest.raises(ListenerStopped) as stopped:
        listen_through(monkeypatch, inbox,
                       (ev.TemporaryBanEv, SimpleNamespace(Code=402, Expire=3600)))

    assert "402" in str(stopped.value) and "3600" in str(stopped.value)


def test_whatsapp_refusing_an_outdated_client_stops_the_listener_with_the_upgrade(sdk, monkeypatch):
    # neonize 0.4.3 got "Client outdated (405)" at every connect and the
    # listener kept retrying with only a raw log line to show for it (#2853).
    import neonize.events as ev

    inbox = Inbox("whatsapp")

    with pytest.raises(ListenerStopped) as stopped:
        listen_through(monkeypatch, inbox, (ev.ClientOutdatedEv, SimpleNamespace()))

    assert "rejected this client as outdated (405)" in str(stopped.value)
    assert "connectonion[whatsapp]" in str(stopped.value)


def test_an_ordinary_disconnection_is_logged_and_survived(sdk, monkeypatch):
    # The SDK reconnects from these. Logging them is what makes a later gap
    # visible; stopping on them would take the listener down every time a
    # laptop's wifi blinked.
    import neonize.events as ev

    inbox = Inbox("whatsapp")

    listen_through(monkeypatch, inbox,
                   (ev.DisconnectedEv, SimpleNamespace(status=0)),
                   (ev.KeepAliveTimeoutEv, SimpleNamespace(ErrorCount=2, LastSuccess=0)),
                   (ev.KeepAliveRestoredEv, SimpleNamespace()))

    log = (inbox.root / "log").read_text(encoding="utf-8")
    assert "disconnected" in log and "keepalive timed out" in log and "keepalive restored" in log


def test_a_fatal_event_asks_the_socket_to_close(sdk, monkeypatch):
    # Not just a flag: the connection has to actually be told to stop, or the
    # process keeps the socket it can no longer use.
    import neonize.events as ev

    sockets = []
    monkeypatch.setattr("neonize.client.NewClient",
                        lambda path: sockets.append(Socket((ev.LoggedOutEv, SimpleNamespace(Reason="401"))))
                        or sockets[-1])
    with pytest.raises(ListenerStopped):
        WhatsApp().run(Inbox("whatsapp"))

    assert sockets[0].disconnected is True


def test_a_healthy_connection_raises_nothing(sdk, monkeypatch):
    import neonize.events as ev

    inbox = Inbox("whatsapp")

    listen_through(monkeypatch, inbox, (ev.ConnectedEv, SimpleNamespace()))

    assert "connected as" in (inbox.root / "log").read_text(encoding="utf-8")


# ---- setup -----------------------------------------------------------------

def test_the_first_listen_is_not_told_to_run_listen():
    # missing() gates every verb, and linking happens inside listen itself.
    assert WhatsApp().missing() == []


def test_check_names_the_extra_when_the_library_is_absent(monkeypatch):
    monkeypatch.setitem(sys.modules, "neonize", None)

    problems = WhatsApp().check()

    assert len(problems) == 1
    assert "pip install 'connectonion[whatsapp]'" in problems[0]


def neonize_import_raises(monkeypatch, exc):
    """neonize installed, and importing it failing the way the OS made it fail.

    Not `sys.modules[...] = None`, which is how the test above stages an absent
    package: the distinction being tested is precisely between "pip has not run"
    and "pip ran and the import still fails", so the two have to be staged
    differently."""
    import builtins

    real = builtins.__import__

    def fake(name, *args, **kwargs):
        if name == "neonize":
            raise exc
        return real(name, *args, **kwargs)

    monkeypatch.delitem(sys.modules, "neonize", raising=False)
    monkeypatch.setattr(builtins, "__import__", fake)


def test_a_missing_system_library_is_not_reported_as_a_missing_pip_package(monkeypatch):
    # neonize imports python-magic, which binds to libmagic — a system library
    # pip cannot install. Answering with the extra sends someone to rerun a pip
    # command that already succeeded, and that will succeed again, and that will
    # never fix this.
    neonize_import_raises(monkeypatch, ImportError("failed to find libmagic.  Check your installation"))
    monkeypatch.setattr(sys, "platform", "darwin")

    problems = WhatsApp().check()

    assert len(problems) == 1
    assert "pip install" not in problems[0]
    assert "brew install libmagic" in problems[0]


def test_the_system_library_is_named_for_the_platform_in_hand(monkeypatch):
    neonize_import_raises(monkeypatch, ImportError("failed to find libmagic.  Check your installation"))
    monkeypatch.setattr(sys, "platform", "linux")

    problems = WhatsApp().check()

    assert "apt install libmagic1" in problems[0]
    assert "brew" not in problems[0]


def test_an_import_failure_we_cannot_name_still_carries_its_own_message(monkeypatch):
    # Guessing a fix for an error we do not recognise is how the libmagic
    # answer got written; the real message is what someone can search.
    neonize_import_raises(monkeypatch, ImportError("libz.so.1: cannot open shared object file"))

    problems = WhatsApp().check()

    assert "libz.so.1: cannot open shared object file" in problems[0]
    assert "pip install" not in problems[0]


def test_check_says_how_to_link_a_device_when_none_is(sdk, monkeypatch):
    monkeypatch.setattr(WhatsApp, "protocol_snapshot", lambda self: None)

    problems = WhatsApp().check()

    assert len(problems) == 1
    assert "co whatsapp listen" in problems[0]
    assert "Linked devices" in problems[0]


def session_db(path, *, devices):
    """A session file shaped like whatsmeow's: the device table, with a row
    only once a phone has confirmed the link."""
    import sqlite3

    with sqlite3.connect(path) as db:
        db.execute("create table whatsmeow_device (jid text primary key)")
        for n in range(devices):
            db.execute("insert into whatsmeow_device values (?)", (f"{OWN}.0:{n}@{USER_SERVER}",))
    return path


def test_check_passes_once_a_device_is_linked(sdk, tmp_path, monkeypatch):
    monkeypatch.setenv("WHATSAPP_SESSION", str(session_db(tmp_path / "session.db", devices=1)))
    monkeypatch.setattr(WhatsApp, "protocol_snapshot", lambda self: time.time())

    assert WhatsApp().check() == []


def test_a_session_whose_qr_was_never_scanned_is_not_a_linked_device(sdk, tmp_path, monkeypatch):
    # What a failed or abandoned scan leaves: listen created the file for the QR,
    # no phone confirmed. check used to pass here, so a user whose scan had
    # failed was told everything was ready. Reproduced live on 1.8.6a1.
    monkeypatch.setenv("WHATSAPP_SESSION", str(session_db(tmp_path / "session.db", devices=0)))
    monkeypatch.setattr(WhatsApp, "protocol_snapshot", lambda self: time.time())

    problems = WhatsApp().check()

    assert len(problems) == 1
    # Both stories, because the file cannot tell them apart.
    assert "No linked device" in problems[0]
    assert "logged out from the phone" in problems[0]
    assert "co whatsapp listen" in problems[0]


def test_a_session_file_that_is_not_a_database_is_not_a_linked_device(sdk, tmp_path, monkeypatch):
    monkeypatch.setenv("WHATSAPP_SESSION", str(tmp_path / "session.db"))
    (tmp_path / "session.db").write_bytes(b"not sqlite")
    monkeypatch.setattr(WhatsApp, "protocol_snapshot", lambda self: time.time())

    assert "No linked device" in WhatsApp().check()[0]


def test_an_old_protocol_snapshot_is_reported_before_it_fails_namelessly(sdk, tmp_path, monkeypatch):
    monkeypatch.setenv("WHATSAPP_SESSION", str(session_db(tmp_path / "session.db", devices=1)))
    monkeypatch.setattr(WhatsApp, "protocol_snapshot", lambda self: time.time() - 400 * 86400)

    problems = WhatsApp().check()

    assert len(problems) == 1
    assert "400 days old" in problems[0]
    assert "newer neonize" in problems[0]


def test_the_session_lives_under_the_inbox_unless_it_is_pointed_elsewhere(monkeypatch, tmp_path):
    assert WhatsApp().session_path.name == "session.db"
    monkeypatch.setenv("WHATSAPP_SESSION", str(tmp_path / "elsewhere.db"))
    assert WhatsApp().session_path == tmp_path / "elsewhere.db"


def test_whatsapp_is_a_provider_by_name():
    assert "whatsapp" in PROVIDERS
    assert provider("whatsapp").name == "whatsapp"


# ---- outbound --------------------------------------------------------------

def wait_for_ticket(spool, timeout=5.0):
    """The ticket of the request `send` just wrote, once it is on disk."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        pending = list(spool.glob("*.json")) if spool.exists() else []
        if pending:
            return pending[0].name[: -len(".json")]
        time.sleep(0.01)
    raise AssertionError("send never wrote a request into the outbox")


def drain_once(bot, inbox):
    """One pass of the listener's sender thread, then stop."""
    stop = threading.Event()
    thread = threading.Thread(target=bot._drain_outbox, args=(inbox, stop), daemon=True)
    thread.start()
    return stop, thread


# ---- reactions: the queue, made visible from inside the chat ----------------

def reacting_bot(reactions):
    """A connected bot whose reactions are recorded instead of sent."""
    bot = linked(WhatsApp(), ids=(OWN, OWN_LID))
    bot._react_now = lambda chat, message_id, emoji, sender: (
        reactions.append((chat, message_id, emoji, sender)) or "3EB0REACT")
    return bot


def addressed(message_id="AC8191", mentioned=True):
    return Message(id=message_id, chat=f"1203630000000@{GROUP_SERVER}",
                   sender=f"{PEER}@{USER_SERVER}", text="那个价格表还是不对",
                   mentioned=mentioned, at="2026-09-17T04:27:57Z", thread=None)


def test_a_message_we_would_answer_is_reacted_to_as_it_is_queued(sdk):
    # From the group's side, the gap between "asked" and "answered" is currently
    # indistinguishable from the bot being down. The reaction is the receipt.
    reactions = []
    bot = reacting_bot(reactions)
    inbox = Inbox("whatsapp")

    bot.take(inbox, addressed())

    assert reactions == [(f"1203630000000@{GROUP_SERVER}", "AC8191", SEEN, f"{PEER}@{USER_SERVER}")]
    assert [m.id for m in inbox.list_messages()] == ["AC8191"]


def test_a_group_message_not_addressed_to_us_is_not_reacted_to(sdk):
    # It is still recorded — context is kept — but the bot has no business
    # marking messages nobody asked it about.
    reactions = []
    bot = reacting_bot(reactions)
    inbox = Inbox("whatsapp")

    bot.take(inbox, addressed(mentioned=False))

    assert reactions == []
    assert [m.id for m in inbox.list_messages()] == ["AC8191"]


def test_a_duplicate_is_not_reacted_to_a_second_time(sdk):
    reactions = []
    bot = reacting_bot(reactions)
    inbox = Inbox("whatsapp")

    bot.take(inbox, addressed())
    bot.take(inbox, addressed())

    assert len(reactions) == 1


def test_a_reaction_that_fails_is_a_log_line_not_a_dead_listener(sdk):
    # This runs inside the MessageEv handler, where an exception is a Go-side
    # panic that takes the listener down. A receipt is never worth the process.
    def explode(*_args):
        raise RuntimeError("rate limited")

    bot = linked(WhatsApp(), ids=(OWN, OWN_LID))
    bot._react_now = explode
    inbox = Inbox("whatsapp")

    bot.take(inbox, addressed())

    assert [m.id for m in inbox.list_messages()] == ["AC8191"]
    assert "rate limited" in (inbox.root / "log").read_text(encoding="utf-8")


def test_reactions_can_be_turned_off(sdk, monkeypatch):
    # A visible action in someone else's group needs a way to stop.
    monkeypatch.setenv("CO_INBOX_REACT", "0")
    reactions = []
    bot = reacting_bot(reactions)

    bot.take(Inbox("whatsapp"), addressed())

    assert reactions == []


def test_a_reaction_reaches_the_listener_through_the_spool(sdk):
    # `react` is called from `reply`, which is a different process: WhatsApp
    # allows one socket per device, so it queues like every other outbound.
    built = {}
    bot = WhatsApp()
    bot._client = SimpleNamespace(
        send_message=lambda to, message: SimpleNamespace(ID="3EB0REACT"),
        build_reaction=lambda chat, sender, message_id, reaction: built.update(
            chat=chat.User, sender=sender.User, message_id=message_id, reaction=reaction) or "built",
    )
    inbox = Inbox("whatsapp")
    stop, thread = drain_once(bot, inbox)
    try:
        assert bot.react(f"1203630000000@{GROUP_SERVER}", "AC8191", ANSWERING,
                         sender=f"{PEER}@{USER_SERVER}") == "3EB0REACT"
    finally:
        stop.set()
        thread.join(timeout=5)

    assert built == {"chat": "1203630000000", "sender": PEER,
                     "message_id": "AC8191", "reaction": ANSWERING}


def test_the_two_reactions_are_different(sdk):
    # The pair is the point: one marker that never changes says nothing about
    # whether anything is happening.
    assert SEEN != ANSWERING


def test_send_hands_the_text_to_the_listener_and_returns_its_id(sdk):
    bot = WhatsApp()
    bot._client = SimpleNamespace(send_message=lambda to, text: SimpleNamespace(ID="3EB0SENT"))
    inbox = Inbox("whatsapp")
    stop, thread = drain_once(bot, inbox)
    try:
        assert bot.send(f"1203630000000@{GROUP_SERVER}", "on it") == "3EB0SENT"
    finally:
        stop.set()
        thread.join(timeout=5)

    # Request, answer and both staging files are consumed: a spool that grows
    # by two files per reply would fill a disk over a long-running listener.
    assert list((inbox.root / "outbox").iterdir()) == []


def test_a_reply_quotes_the_message_it_answers(sdk):
    # `reply` recorded reply_to in sent.jsonl while the message that left was a
    # loose one: the spool carried the id and the far end read only chat and
    # text. In a busy group the answer then has no visible link to the question,
    # and the ledger says it does.
    bot = WhatsApp()
    quoted_with = {}
    bot._client = SimpleNamespace(
        send_message=lambda to, message: SimpleNamespace(ID="3EB0SENT"),
        build_reply_message=lambda text, quoted: quoted_with.update(
            text=text, id=quoted.Info.ID, sender=quoted.Info.MessageSource.Sender.User,
            quoted_text=quoted.Message.conversation) or "built",
    )
    inbox = Inbox("whatsapp")
    inbox.deliver(Message(id="AC8191", chat=f"1203630000000@{GROUP_SERVER}",
                          sender=f"{PEER}@{USER_SERVER}", text="那个价格表还是不对",
                          mentioned=True, at="2026-09-17T04:27:57Z", thread=None))
    stop, thread = drain_once(bot, inbox)
    try:
        assert bot.send(f"1203630000000@{GROUP_SERVER}", "on it", reply_to="AC8191") == "3EB0SENT"
    finally:
        stop.set()
        thread.join(timeout=5)

    assert quoted_with == {"text": "on it", "id": "AC8191", "sender": PEER,
                           "quoted_text": "那个价格表还是不对"}


def test_a_plain_send_does_not_quote_anything(sdk):
    bot = WhatsApp()
    calls = []
    bot._client = SimpleNamespace(
        send_message=lambda to, message: SimpleNamespace(ID="3EB0SENT"),
        build_reply_message=lambda text, quoted: calls.append(text) or "built",
    )
    inbox = Inbox("whatsapp")
    stop, thread = drain_once(bot, inbox)
    try:
        bot.send(f"1203630000000@{GROUP_SERVER}", "on it")
    finally:
        stop.set()
        thread.join(timeout=5)

    assert calls == []


def test_a_reply_to_a_message_we_no_longer_have_still_goes_out(sdk):
    # The quote is reconstructed from the stored record. A message that aged out
    # of received.jsonl must not cost the person their answer — the reply lands
    # in the right chat, unquoted, rather than failing.
    bot = WhatsApp()
    bot._client = SimpleNamespace(
        send_message=lambda to, message: SimpleNamespace(ID="3EB0SENT"),
        build_reply_message=lambda text, quoted: (_ for _ in ()).throw(
            AssertionError("nothing to quote; should not have been called")),
    )
    inbox = Inbox("whatsapp")
    stop, thread = drain_once(bot, inbox)
    try:
        assert bot.send(f"1203630000000@{GROUP_SERVER}", "on it", reply_to="GONE") == "3EB0SENT"
    finally:
        stop.set()
        thread.join(timeout=5)


def test_an_answer_that_is_not_there_yet_is_waited_for_not_read(sdk, monkeypatch):
    """The failure CI found: `write_text` creates an empty file before it
    writes, so a reader polling `exists()` could read zero bytes and die with
    `JSONDecodeError: Expecting value: line 1 column 1`. `send` must treat an
    unreadable answer as one that has not arrived."""
    monkeypatch.setattr("connectonion.inbox.whatsapp.SEND_TIMEOUT_SECONDS", 10.0)
    spool = Inbox("whatsapp").root / "outbox"
    bot = WhatsApp()
    answered = {}

    def ask():
        try:
            answered["id"] = bot.send(f"{PEER}@{USER_SERVER}", "on it")
        except Exception as exc:  # recorded, so the assert names it
            answered["error"] = exc

    caller = threading.Thread(target=ask, daemon=True)
    caller.start()
    try:
        ticket = wait_for_ticket(spool)
        # Exactly what the racing writer exposed: the name is there, the
        # content is not.
        (spool / f"{ticket}.result").write_text("")
        time.sleep(0.3)
        assert answered == {}, f"send did not survive an empty answer: {answered}"

        (spool / f"{ticket}.result").write_text(json.dumps({"id": "3EB0LATE"}))
        caller.join(timeout=5)
    finally:
        caller.join(timeout=5)

    assert answered == {"id": "3EB0LATE"}


def test_the_listener_addresses_the_chat_the_question_was_asked_in(sdk):
    bot = WhatsApp()
    seen = {}

    def record(to, text):
        seen["to"] = (to.User, to.Server)
        seen["text"] = text
        return SimpleNamespace(ID="X")

    bot._client = SimpleNamespace(send_message=record)
    stop, thread = drain_once(bot, Inbox("whatsapp"))
    try:
        bot.send(f"1203630000000@{GROUP_SERVER}", "on it")
    finally:
        stop.set()
        thread.join(timeout=5)

    assert seen == {"to": ("1203630000000", GROUP_SERVER), "text": "on it"}


def test_a_refusal_from_whatsapp_reaches_the_process_that_asked(sdk):
    bot = WhatsApp()

    def refuse(to, text):
        raise RuntimeError("not-authorized")

    bot._client = SimpleNamespace(send_message=refuse)
    inbox = Inbox("whatsapp")
    stop, thread = drain_once(bot, inbox)
    try:
        with pytest.raises(RuntimeError, match="not-authorized"):
            bot.send(f"{PEER}@{USER_SERVER}", "on it")
    finally:
        stop.set()
        thread.join(timeout=5)

    assert "send to" in inbox.logfile.read_text()


def test_with_no_listener_send_says_what_to_start_instead_of_opening_a_second_socket(sdk, monkeypatch):
    monkeypatch.setattr("connectonion.inbox.whatsapp.SEND_TIMEOUT_SECONDS", 0.2)

    with pytest.raises(RuntimeError, match="co whatsapp listen"):
        WhatsApp().send(f"{PEER}@{USER_SERVER}", "anyone there")

    spool = Inbox("whatsapp").root / "outbox"
    assert list(spool.iterdir()) == []  # the abandoned request is not left to be sent later


def test_an_unreadable_spool_file_is_discarded_rather_than_retried_forever(sdk):
    bot = WhatsApp()
    inbox = Inbox("whatsapp")
    spool = inbox.root / "outbox"
    spool.mkdir(parents=True, exist_ok=True)
    (spool / "1-garbage.json").write_text("{not json")

    stop, thread = drain_once(bot, inbox)
    deadline = time.monotonic() + 5
    while (spool / "1-garbage.json").exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    stop.set()
    thread.join(timeout=5)

    assert not (spool / "1-garbage.json").exists()


def test_a_half_written_request_is_never_glob_ed_as_a_send(sdk):
    # send() stages to `<ticket>.json.partial` and renames, so the listener's
    # *.json glob only ever sees a complete payload.
    bot = WhatsApp()
    sent = []
    bot._client = SimpleNamespace(send_message=lambda to, text: (sent.append(text), SimpleNamespace(ID="X"))[1])
    inbox = Inbox("whatsapp")
    spool = inbox.root / "outbox"
    spool.mkdir(parents=True, exist_ok=True)
    (spool / "1-partial.json.partial").write_text('{"chat": "x@s.whats')

    stop, thread = drain_once(bot, inbox)
    try:
        bot.send(f"{PEER}@{USER_SERVER}", "complete")
    finally:
        stop.set()
        thread.join(timeout=5)

    assert sent == ["complete"]


# ---- media arrives as bytes, not as a rumour (#1619) ----

def media_event(kind_field="imageMessage", message_id="3EB0MEDIA"):
    """A media MessageEv: the protobuf field name is what `_kind` reads."""
    descriptor = SimpleNamespace(name=kind_field, type=11, label=1, is_repeated=False,
                                 TYPE_MESSAGE=11, LABEL_REPEATED=3)
    variant = SimpleNamespace(contextInfo=None, mimetype="image/jpeg")
    message = SimpleNamespace(text="", ListFields=lambda: [(descriptor, variant)])
    return SimpleNamespace(
        Info=SimpleNamespace(
            ID=message_id,
            Timestamp=SimpleNamespace(seconds=1756808267),
            MessageSource=SimpleNamespace(Chat=jid(PEER), Sender=jid(PEER), IsFromMe=False, IsGroup=False),
        ),
        Message=message,
    )


def test_a_photo_is_fetched_while_its_keys_are_still_in_hand(tmp_path, sdk):
    """The media keys live in the protobuf and `to_message` drops it, so a later
    `download <id>` has nothing to download from — and WhatsApp expires the bytes
    server-side anyway. The only moment the file is reachable is the moment it
    arrives, so that is when it is fetched."""
    from connectonion.inbox.whatsapp import WhatsApp
    inbox = Inbox("whatsapp", tmp_path)
    asked = {}

    class Client:
        def download_any(self, message, path=None):
            asked["message"] = message
            Path(path).write_bytes(b"\xff\xd8\xff" + b"jpeg bytes")
            return None

    provider = linked(WhatsApp())
    event = media_event()
    message = provider.to_message(event)
    provider.fetch_media(inbox, message, event, Client())

    assert message.kind == "image"
    saved = Path(message.media["path"])
    assert saved.is_file() and saved.read_bytes().endswith(b"jpeg bytes")
    assert saved.parent == tmp_path / "media"
    assert message.media["size"] == 13 and message.media["mime"] == "image/jpeg"
    assert "error" not in message.media
    assert asked["message"] is event.Message   # the protobuf, not a copy of the record


def test_a_document_keeps_its_own_extension_and_name(tmp_path, sdk):
    """A PDF saved as `<id>.bin` was a file neither `read_file` nor a person
    browsing media/ could place (#2853). The real name is on documentMessage."""
    from connectonion.inbox.whatsapp import WhatsApp

    class Client:
        def download_any(self, message, path=None):
            Path(path).write_bytes(b"%PDF-1.7 itinerary")

    provider = linked(WhatsApp())
    event = media_event("documentMessage", message_id="3EB0DOC")
    variant = event.Message.ListFields()[0][1]
    variant.mimetype, variant.fileName = "application/pdf", "Acme itinerary.PDF"
    message = provider.to_message(event)
    provider.fetch_media(Inbox("whatsapp", tmp_path), message, event, Client())

    assert Path(message.media["path"]).name == "3EB0DOC.PDF"
    assert message.media["name"] == "Acme itinerary.PDF"
    assert message.media["mime"] == "application/pdf"


def test_a_media_download_that_fails_says_so_on_the_message(tmp_path, sdk):
    """Expired media is the normal failure and a zero-byte file is worse than an
    error: a caller reads an empty document as an empty document."""
    from connectonion.inbox.whatsapp import WhatsApp
    inbox = Inbox("whatsapp", tmp_path)

    class Gone:
        def download_any(self, message, path=None):
            raise RuntimeError("media not found on server (410)")

    provider = linked(WhatsApp())
    event = media_event()
    message = provider.to_message(event)
    provider.fetch_media(inbox, message, event, Gone())

    assert "path" not in message.media
    assert "410" in message.media["error"]
    assert not (tmp_path / "media").exists() or not any((tmp_path / "media").iterdir())


def test_text_messages_never_touch_the_media_path(tmp_path, sdk):
    from connectonion.inbox.whatsapp import WhatsApp

    class Never:
        def download_any(self, message, path=None):
            raise AssertionError("a text message asked for a download")

    provider = linked(WhatsApp())
    plain = event(text="ship it", group=False)
    message = provider.to_message(plain)
    provider.fetch_media(Inbox("whatsapp", tmp_path), message, plain, Never())
    assert message.media is None


def test_a_saved_media_path_survives_the_queue_file(tmp_path, sdk):
    """`receive` reads the record back from disk; a path that does not round-trip
    is a path the consumer never sees."""
    inbox = Inbox("whatsapp", tmp_path)
    message = Message(id="m1", chat="c1", sender="s1", text="", at="2026-09-22T00:00:00Z",
                      kind="image", media={"path": str(tmp_path / "media" / "m1.jpg"),
                                           "mime": "image/jpeg", "size": 13})
    inbox.deliver(message)
    back = Message.from_dict(json.loads(message.to_json()))
    assert back.media == message.media
    assert '"media"' in inbox.received.read_text()


# ---- the user's own messages are kept for the notebook, not delivered (#1625) ----

def test_what_the_user_types_on_their_phone_is_kept_but_never_queued(tmp_path, sdk):
    """`to_message` drops every IsFromMe event so the bot never answers itself --
    which also threw away everything the user typed on their phone, the part a
    notebook built on the user's own words needs most. It is kept in own.jsonl,
    a record file, and still never reaches new/ where a consumer would answer it."""
    inbox = Inbox("whatsapp", tmp_path)

    class Client:
        def download_any(self, message, path=None):
            raise AssertionError("a text message asked for a download")

    provider = linked(WhatsApp())
    mine = event(text="keep the price at 210", group=True, from_me=True, message_id="3EB0MINE")
    assert provider.to_message(mine) is None                   # still never delivered
    provider.keep_own(inbox, mine, Client())
    rows = [json.loads(line) for line in (tmp_path / "own.jsonl").read_text().splitlines()]
    assert [(r["id"], r["text"]) for r in rows] == [("3EB0MINE", "keep the price at 210")]
    assert not any(inbox.new.iterdir())                        # nothing queued for a consumer
    provider.keep_own(inbox, mine, Client())                   # the same event twice is kept once
    assert len((tmp_path / "own.jsonl").read_text().splitlines()) == 1


class PairingSocket(Socket):
    """An unlinked device: the socket comes up and shows QR codes until a phone links it.

    `event` is an object, as neonize's is: called as a decorator for an event
    type, and with `.qr` to replace the QR printer.
    """

    def __init__(self, code="H7J4-6CTZ", refuse=""):
        super().__init__()
        self.code, self.refuse = code, refuse
        self.asked, self.answered, self.qr = [], threading.Event(), None
        self.ended = threading.Event()
        socket = self

        class Events:
            def __call__(self, kind):
                return Socket.event(socket, kind)

            def qr(self, handler):
                socket.qr = handler

        self.event = Events()

    def PairPhone(self, phone, show_push_notification):
        self.asked.append(phone)
        self.answered.set()
        if self.refuse:
            raise RuntimeError(self.refuse)
        return self.code

    def connect(self):
        for data in (b"qr-1", b"qr-2", b"qr-3"):   # it rotates while nobody scans
            self.qr(self, data)
        self.answered.wait(5)
        if self.refuse:     # the real one returns once the listener disconnects it
            self.ended.wait(5)
        else:
            time.sleep(0.2)   # the code thread prints after PairPhone returns

    def disconnect(self):
        super().disconnect()
        self.ended.set()


def test_listen_with_a_phone_prints_a_code_to_type_instead_of_a_qr(sdk, monkeypatch, capsys):
    """#2161: a QR rotating every ~20 s could not be relayed to an owner who was not at the screen."""
    inbox = Inbox("whatsapp")
    socket = PairingSocket()
    monkeypatch.setattr("neonize.client.NewClient", lambda path: socket)

    WhatsApp().run(inbox, phone="61412345678")

    assert socket.asked == ["61412345678"]          # once, however many QRs went by
    err = capsys.readouterr().err
    assert "Pairing code: H7J4-6CTZ" in err
    assert "Link with phone number instead" in err
    assert "pairing code issued" in (inbox.root / "log").read_text(encoding="utf-8")


def test_a_number_whatsapp_will_not_pair_stops_the_listener_with_its_reason(sdk, monkeypatch):
    inbox = Inbox("whatsapp")
    socket = PairingSocket(refuse="phone number is not registered")
    monkeypatch.setattr("neonize.client.NewClient", lambda path: socket)

    with pytest.raises(ListenerStopped) as stopped:
        WhatsApp().run(inbox, phone="61412345678")

    assert "phone number is not registered" in str(stopped.value)
    assert "without --phone" in str(stopped.value)
    assert socket.disconnected


def test_a_millisecond_timestamp_is_the_real_time_not_now():
    # neonize's live MessageInfo.Timestamp is milliseconds. As seconds it is
    # out of range: ValueError on POSIX (silently "now"), OSError 22 on
    # Windows, where every incoming message was skipped.
    from connectonion.inbox.whatsapp import _iso

    assert _iso(1756808267000) == "2025-09-02T10:17:47Z"
    assert _iso(1756808267) == "2025-09-02T10:17:47Z"
    assert _iso(SimpleNamespace(seconds=1756808267)) == "2025-09-02T10:17:47Z"


# ---- what a reaction points at (#3226) ---------------------------------------

def test_a_reaction_says_which_message_it_is_on_and_what_that_said(sdk):
    # A 👍 on one of two videos means nothing without the message it is on;
    # its key names that message, and the log has what the message said.
    bot = reacting_bot([])
    inbox = Inbox("whatsapp")
    inbox.deliver(Message(id="3EB0COVER", chat=f"1203630000000@{GROUP_SERVER}", sender=f"{PEER}@{USER_SERVER}",
                          text="Cover for the launch video, v2", at="2026-11-17T08:00:00Z"))
    thumbs = variant("reactionMessage", text="👍")
    thumbs.Info.ID = "3EB0THUMB"
    thumbs.Message.reactionMessage = SimpleNamespace(
        key=SimpleNamespace(ID="3EB0COVER", fromMe=False, participant=f"{PEER}@{USER_SERVER}"))

    bot.take(inbox, bot.to_message(thumbs))

    record = inbox.lookup("3EB0THUMB").to_dict()
    assert record["quoted"]["id"] == "3EB0COVER"
    assert record["reply_to"] == f'↩ reacting to {PEER}: "Cover for the launch video, v2" (id 3EB0COVER)'


def test_a_reaction_with_no_key_is_recorded_as_before(sdk):
    bot = linked(WhatsApp(), ids=(OWN, OWN_LID))

    message = bot.to_message(variant("reactionMessage", text="👍"))

    assert message.quoted is None and "reply_to" not in message.to_dict()
