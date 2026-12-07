from email import policy
from email.parser import BytesParser
import base64
import json
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from connectonion.rem.files import RemError
from connectonion.rem.gmail_device_cards import GmailDeviceCards, SUBJECT, USERINFO
from connectonion.useful_tools.gmail import Gmail


def test_only_the_verified_current_google_login_supplies_the_card_account():
    gmail = Mock()
    gmail.get_account_email.return_value = "owner@example.com"
    transport = gmail._get_service.return_value._http
    transport.request.return_value = (
        SimpleNamespace(status=200),
        json.dumps({"id": "12345", "email": "Owner@example.com", "verified_email": True}),
    )
    cards = GmailDeviceCards(gmail)
    assert cards.account_id() == "google:12345"
    transport.request.assert_called_once_with(USERINFO, redirections=0)
    gmail.get_account_email.return_value = "somebody@example.com"
    with pytest.raises(RemError, match="own mailbox"):
        cards.account_id()


def test_card_draft_round_trip_paginates_and_never_sets_recipients():
    gmail = Mock()
    gmail._encode_message.side_effect = Gmail._encode_message
    cards = GmailDeviceCards(gmail)
    drafts = gmail._get_service.return_value.users.return_value.drafts.return_value
    cards.save_card(None, '{"card":"test"}')
    cards.save_card("first", '{"card":"test"}')
    sent = drafts.create.call_args.kwargs
    assert sent["userId"] == "me"
    message = BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(sent["body"]["message"]["raw"]))
    assert message["Subject"] == SUBJECT
    assert all(message[key] is None for key in ("To", "Cc", "Bcc"))
    assert drafts.update.call_args.kwargs["id"] == "first"
    drafts.send.assert_not_called()

    drafts.list.return_value.execute.side_effect = [
        {"drafts": [{"id": "first"}], "nextPageToken": "next"},
        {"drafts": [{"id": "second"}]},
    ]
    payload = {"mimeType": "text/plain", "headers": [{"name": "Subject", "value": SUBJECT}],
               "body": {"data": base64.urlsafe_b64encode(message.get_content().encode()).decode()}}
    drafts.get.return_value.execute.side_effect = [
        {"message": {"payload": payload}},
        {"message": {"payload": {**payload, "headers": [*payload["headers"], {"name": "Cc", "value": "x"}]}}},
    ]
    assert list(cards.cards()) == [("first", '{"card":"test"}\n'), ("second", None)]
    assert drafts.list.call_args_list == [
        call(userId="me", q='subject:"ConnectOnion REM device card"', maxResults=100, pageToken=None),
        call(userId="me", q='subject:"ConnectOnion REM device card"', maxResults=100, pageToken="next"),
    ]
