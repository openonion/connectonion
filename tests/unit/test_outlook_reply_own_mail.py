"""co outlook reply on an email the owner sent goes on to the people it was sent to, not back to the owner.

Graph addresses a reply to the sender. Nothing here reached Microsoft.
"""
import pytest

from connectonion.provider_credentials import ProviderCredentials
from connectonion.useful_tools.outlook import Outlook


def _people(*addresses):
    return [{"emailAddress": {"address": address}} for address in addresses]


@pytest.fixture
def mail(monkeypatch):
    """An Outlook client whose one email, m1, was sent by the owner to two people."""
    client = Outlook.__new__(Outlook)
    client._credentials = ProviderCredentials("microsoft", {"MICROSOFT_SCOPES": "Mail.ReadWrite Mail.Send",
                                                            "MICROSOFT_EMAIL": "Me@example.test"})
    client.message = {"from": _people("me@Example.test")[0], "toRecipients": _people("bob@example.com", "dana@example.com")}
    client.wrote = []

    def request(method, path, **kwargs):
        if method == "GET":
            return client.message
        client.wrote.append((method, path.rsplit("/", 1)[-1], kwargs.get("json")))
        return {"id": "draft-1", "webLink": "https://outlook.example"}

    client._request = request
    return client


def test_a_follow_up_goes_to_the_people_the_email_went_to(mail):
    mail.reply("m1", "Any news?")
    assert mail.wrote == [("POST", "reply", {
        "comment": "<p>Any news?</p>", "message": {"toRecipients": _people("bob@example.com", "dana@example.com")}})]


@pytest.mark.parametrize("options", [{"draft": True}, {"send_at": "2027-01-06T15:30:00Z"}])
def test_a_draft_and_a_scheduled_follow_up_do_too(mail, options):
    mail.reply("m1", "Any news?", **options)
    [change] = [sent for method, _, sent in mail.wrote if method == "PATCH"]
    assert change["toRecipients"] == _people("bob@example.com", "dana@example.com")


def test_mail_from_someone_else_is_still_addressed_by_graph(mail):
    mail.message["from"] = _people("bob@example.com")[0]
    mail.reply("m1", "Thanks")
    assert mail.wrote == [("POST", "reply", {"comment": "<p>Thanks</p>"})]


def test_a_recipient_named_by_the_caller_wins(mail):
    mail.reply("m1", "Any news?", to="lee@example.com")
    assert mail.wrote[0][2]["message"]["toRecipients"] == _people("lee@example.com")


def test_reply_all_is_left_to_graph(mail):
    mail.reply("m1", "Any news?", reply_all=True)
    assert mail.wrote == [("POST", "replyAll", {"comment": "<p>Any news?</p>"})]
