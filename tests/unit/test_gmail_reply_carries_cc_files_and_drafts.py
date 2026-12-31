"""co gmail reply keeps the thread and still carries a CC, a file, everyone, or waits as a draft (#3260).

The case behind it (names changed): Dana asked in an existing thread for a
corrected signed letter, with Sam copied. `reply` took only a body, so the
answer went out through `draft create` as a new thread the partner received
without the conversation it answered.
"""
import base64
import email
from email.header import decode_header, make_header
from email.utils import getaddresses
from unittest.mock import MagicMock

import pytest

from connectonion.useful_tools.gmail import Gmail

ORIGINAL = [
    ("From", "Dana Partner <dana@uni.example.edu>"),
    ("To", "Me <me@mybiz.com>, Lee Office <lee@uni.example.edu>"),
    ("Cc", "Sam Colleague <sam@mybiz.com>"),
    ("Subject", "Signed letter"),
    ("Message-ID", "<letter@uni.example.edu>"),
]


def _gmail(tmp_path, headers=ORIGINAL):
    gmail = Gmail.__new__(Gmail)
    gmail._attachment_root = tmp_path.resolve()
    gmail._allow_external_attachments = False
    service = MagicMock()
    service.users().messages().get().execute.return_value = {
        "threadId": "T1", "payload": {"headers": [{"name": k, "value": v} for k, v in headers]}}
    service.users().messages().send().execute.return_value = {"id": "S1"}
    service.users().drafts().create().execute.return_value = {"id": "D1"}

    def stored_draft():
        created = service.users().drafts().create.call_args.kwargs["body"]["message"]
        updated = service.users().drafts().update.call_args
        raw = updated.kwargs["body"]["message"]["raw"] if updated else created["raw"]
        return {"id": "D1", "message": {"raw": raw, "threadId": created.get("threadId")}}
    service.users().drafts().get().execute.side_effect = lambda *a, **k: stored_draft()
    gmail._get_service = lambda: service
    gmail.my_addresses = lambda: {"me@mybiz.com"}
    gmail._require_draft_write_scope = lambda: None
    service.users().messages().send.reset_mock()  # the setup above called it once
    service.users().drafts().create.reset_mock()
    return gmail, service


def _decoded(body):
    return email.message_from_bytes(base64.urlsafe_b64decode(body["raw"] + "=" * (-len(body["raw"]) % 4)))


def _sent(service):
    body = service.users().messages().send.call_args.kwargs["body"]
    return _decoded(body), body


def _people(header):
    """Split as a mail server does, on the raw header, and only then decode the names."""
    return [(str(make_header(decode_header(name))), address) for name, address in getaddresses([header])]


def _files(message):
    return {part.get_filename(): part.get_payload(decode=True) for part in message.walk() if part.get_filename()}


def test_a_reply_carries_a_cc_and_a_file_and_stays_in_its_thread(tmp_path):
    (tmp_path / "letter-signed.pdf").write_bytes(b"%PDF-1.7 corrected")
    gmail, service = _gmail(tmp_path)

    gmail.reply("M1", "Corrected copy attached.", cc="sam@mybiz.com",
                attachments=[str(tmp_path / "letter-signed.pdf")])

    message, body = _sent(service)
    assert body["threadId"] == "T1"
    assert message["To"] == "Dana Partner <dana@uni.example.edu>"
    assert message["Cc"] == "sam@mybiz.com"
    assert message["Subject"] == "Re: Signed letter"
    assert message["In-Reply-To"] == "<letter@uni.example.edu>"
    assert _files(message) == {"letter-signed.pdf": b"%PDF-1.7 corrected"}


def test_reply_all_keeps_everyone_but_me_once(tmp_path):
    gmail, service = _gmail(tmp_path)

    gmail.reply("M1", "Thanks both", reply_all=True, cc="sam@mybiz.com, new@example.com")

    message, _ = _sent(service)
    assert message["To"] == "Dana Partner <dana@uni.example.edu>"
    assert " ".join(message["Cc"].split()) == (
        "Lee Office <lee@uni.example.edu>, Sam Colleague <sam@mybiz.com>, new@example.com")


def test_reply_all_to_my_own_mail_follows_up_with_its_recipients(tmp_path):
    gmail, service = _gmail(tmp_path, [
        ("From", "Me <me@mybiz.com>"), ("To", "me@mybiz.com, dana@uni.example.edu, DANA@uni.example.edu"),
        ("Cc", "sam@mybiz.com, me@mybiz.com"), ("Subject", "Quote"), ("Message-ID", "<q@mybiz.com>")])

    gmail.reply("M1", "Following up", reply_all=True)

    message, _ = _sent(service)
    assert message["To"] == "dana@uni.example.edu"
    assert message["Cc"] == "sam@mybiz.com"


def test_reply_draft_creates_one_complete_message_and_keeps_its_thread_when_edited(tmp_path):
    letter = tmp_path / "letter-signed.pdf"
    letter.write_bytes(b"%PDF-1.7 corrected")
    note = tmp_path / "note.txt"
    note.write_bytes(b"Second attachment")
    gmail, service = _gmail(tmp_path)

    saved = gmail.reply("M1", "Corrected copy attached.", cc="sam@mybiz.com",
                        bcc="audit@mybiz.com", draft=True, attachments=[str(letter), str(note)])

    service.users().messages().send.assert_not_called()
    service.users().drafts().create.assert_called_once()
    service.users().drafts().update.assert_not_called()
    created = service.users().drafts().create.call_args.kwargs["body"]["message"]
    assert created["threadId"] == "T1"
    message = _decoded(created)
    assert message["In-Reply-To"] == "<letter@uni.example.edu>"
    assert message["References"] == "<letter@uni.example.edu>"
    assert (message["To"], message["Cc"], message["Bcc"], message["Subject"]) == (
        "Dana Partner <dana@uni.example.edu>", "sam@mybiz.com", "audit@mybiz.com", "Re: Signed letter")
    assert _files(message) == {"letter-signed.pdf": b"%PDF-1.7 corrected", "note.txt": b"Second attachment"}
    assert saved["id"] == "D1"
    assert [(item["name"], item["source"]) for item in saved["items"]] == [
        ("letter-signed.pdf", "local"), ("note.txt", "local")]

    extra = tmp_path / "extra.txt"
    extra.write_bytes(b"Added after creating the draft")
    gmail.add_draft_attachment("D1", str(extra))
    updated = service.users().drafts().update.call_args.kwargs["body"]["message"]
    assert updated["threadId"] == "T1"
    assert _files(_decoded(updated)) == {**_files(message), "extra.txt": extra.read_bytes()}


def test_a_refused_second_attachment_leaves_no_draft(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    good_file = project / "good.pdf"
    good_file.write_bytes(b"%PDF")
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(b"%PDF")
    gmail, service = _gmail(project)

    with pytest.raises(PermissionError, match="outside the project"):
        gmail.reply("M1", "x", draft=True, attachments=[str(good_file), str(outside)])

    service.users().drafts().create.assert_not_called()
    service.users().drafts().update.assert_not_called()
    service.users().messages().send.assert_not_called()


def test_a_file_outside_the_project_is_refused_before_anything_is_sent(tmp_path):
    outside = tmp_path.parent / "outside-3260.pdf"
    outside.write_bytes(b"%PDF")
    gmail, service = _gmail(tmp_path / "project")
    (tmp_path / "project").mkdir()

    try:
        gmail.reply("M1", "x", attachments=[str(outside)])
    except PermissionError as error:
        assert "outside the project" in str(error)
    else:
        raise AssertionError("an attachment outside the project was accepted")
    finally:
        outside.unlink()
    service.users().messages().send.assert_not_called()


@pytest.mark.parametrize("draft", [False, True])
def test_a_reply_encodes_the_name_and_leaves_the_address_readable(tmp_path, draft):
    gmail, service = _gmail(tmp_path, [
        ("From", "张三 <zhang@example.cn>"), ("Subject", "报价"), ("Message-ID", "<q@example.cn>")])

    gmail.reply("M1", "收到", cc='"李, 四" <li@example.cn>, José <jose@example.com>, plain@example.com',
                bcc="王五 <wang@example.cn>", draft=draft)

    if draft:
        message = _decoded(service.users().drafts().create.call_args.kwargs["body"]["message"])
    else:
        message, _ = _sent(service)
    assert _people(message["To"]) == [("张三", "zhang@example.cn")]
    assert _people(message["Cc"]) == [
        ("李, 四", "li@example.cn"), ("José", "jose@example.com"), ("", "plain@example.com")]
    assert _people(message["Bcc"]) == [("王五", "wang@example.cn")]


def test_a_new_draft_carries_its_files_in_the_one_request_that_creates_it(tmp_path):
    letter = tmp_path / "letter.pdf"
    letter.write_bytes(b"%PDF")
    gmail, service = _gmail(tmp_path)

    saved = gmail.create_draft("dana@uni.example.edu", "Letter", "Attached.", cc="sam@mybiz.com",
                               attachments=[str(letter)])

    created = service.users().drafts().create.call_args.kwargs["body"]["message"]
    message = _decoded(created)
    assert "threadId" not in created
    assert (message["To"], message["Cc"], message["Subject"]) == ("dana@uni.example.edu", "sam@mybiz.com", "Letter")
    assert _files(message) == {"letter.pdf": b"%PDF"}
    assert (saved["id"], [item["name"] for item in saved["attachments"]]) == ("D1", ["letter.pdf"])
    service.users().drafts().create.assert_called_once()
    service.users().messages().send.assert_not_called()


def test_a_reply_draft_keeps_a_long_message_id_as_it_came_also_after_a_file_is_added(tmp_path):
    """Outlook's own IDs run past 78 characters; encoded as text, no mail program finds the mail they name."""
    long_id = f"<{'PSAPR01MB4712' * 6}@PSAPR01MB47123.apcprd01.prod.exchangelabs.com>"
    gmail, service = _gmail(tmp_path, [(k, long_id if k == "Message-ID" else v) for k, v in ORIGINAL])
    (tmp_path / "later.pdf").write_bytes(b"later")

    draft = gmail.reply("M1", "Draft for review.", draft=True)
    created = _decoded(service.users().drafts().create.call_args.kwargs["body"]["message"])
    gmail.add_draft_attachment(draft["id"], str(tmp_path / "later.pdf"))
    updated = _decoded(service.users().drafts().update.call_args.kwargs["body"]["message"])

    for message in (created, updated):
        assert message["In-Reply-To"] == message["References"] == long_id
