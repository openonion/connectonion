"""#3859: a send with no text says so. #3860: Outlook previews and --mailbox advice."""
import pytest

from connectonion.inbox import whatsapp as wa
from connectonion.provider_credentials import ProviderCredentials
from connectonion.useful_tools.outlook import Outlook


def test_a_send_without_text_names_what_is_missing_and_sends_nothing():
    box = wa.WhatsApp.__new__(wa.WhatsApp)
    sent = []
    box._send_now = lambda *a: sent.append(a)
    with pytest.raises(RuntimeError) as caught:
        box._perform({"chat": "123@g.us"})
    assert "no text" in str(caught.value) and "Next:" in str(caught.value)
    assert sent == []


def outlook(scopes="Mail.Read", email="reader@example.test"):
    client = Outlook.__new__(Outlook)
    client._credentials = ProviderCredentials("microsoft", {"MICROSOFT_SCOPES": scopes, "MICROSOFT_EMAIL": email})
    return client


def test_invisible_preheader_padding_is_not_printed():
    padded = "͏‌ " * 40
    rows = outlook()._email_dicts([{"id": "m1", "bodyPreview": padded},
                                   {"id": "m2", "bodyPreview": "Hi​ there͏, see you"}])
    assert rows[0]["snippet"] == "" and rows[1]["snippet"] == "Hi there, see you"
    assert "Preview:" not in outlook()._format_dicts(rows[:1])


def test_your_own_address_as_mailbox_reads_your_own_mailbox():
    from connectonion.useful_tools.outlook_folders import Mailbox
    assert Mailbox(outlook(), "Reader@Example.test").root == "/me"


def test_a_missing_shared_grant_suggests_adding_an_account_not_replacing_this_one():
    from connectonion.useful_tools.outlook_folders import Mailbox
    with pytest.raises(ValueError) as caught:
        Mailbox(outlook(), "quotes@example.test")
    assert "--read-only --add" in str(caught.value)
