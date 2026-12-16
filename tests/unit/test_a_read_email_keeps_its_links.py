"""`co outlook read` used to drop every URL in an HTML mail.

`get_email_body()` renders HTML by deleting every tag:

    body_content = re.sub(r'<[^>]+>', '', body_content)

For `<a href="https://…">Complete the questionnaire</a>` that keeps the words
and throws away the address. The reader is left with an instruction to click
something that is no longer there.

On 2026-08-11 that cost two reference-check questionnaires. Their links carried
a per-recipient token:

    https://forms.example.com/r/AbC123?t=9f2c…

which is not a URL anyone can reconstruct from the anchor text, the sender, or
the subject — unlike a bare marketing link, where you can just visit the site.
The mail was readable, looked complete, and the one thing it existed to deliver
was gone.

So: the words stay where they are, and the address follows in angle brackets —
the convention plain-text mail has used for decades, and one an agent reading
the output can pick up without being taught a new format.
"""

import os
from unittest.mock import patch

import pytest


@pytest.fixture(autouse=True)
def _stub_token_refresh(monkeypatch):
    from connectonion.useful_tools.outlook import Outlook
    monkeypatch.setattr(Outlook, "_refresh_via_backend", lambda self, rt: "test-token")


def body_rendered_from(html: str) -> str:
    """Whatever `co outlook read` would print for this HTML mail."""
    from connectonion.useful_tools.outlook import Outlook

    with patch.dict(os.environ, {"MICROSOFT_SCOPES": "Mail.Read,Mail.Send"}, clear=False):
        outlook = Outlook()
        with patch.object(outlook, "_request", return_value={
            "from": {"emailAddress": {"name": "HR", "address": "hr@example.com"}},
            "toRecipients": [{"emailAddress": {"address": "me@example.com"}}],
            "subject": "Reference check",
            "receivedDateTime": "2026-08-11T00:00:00Z",
            "body": {"contentType": "html", "content": html},
        }):
            return outlook.get_email_body("msg-id")


class TestALinkSurvives:

    def test_the_url_is_kept(self):
        url = "https://forms.example.com/r/AbC123?t=9f2c"
        out = body_rendered_from(f'<p>Please <a href="{url}">complete it</a>.</p>')

        assert url in out, (
            "the anchor's href was dropped; this URL carries a per-recipient "
            "token and cannot be reconstructed from the text around it"
        )

    def test_the_link_text_is_kept_too(self):
        url = "https://forms.example.com/r/AbC123?t=9f2c"
        out = body_rendered_from(f'<p>Please <a href="{url}">complete it</a>.</p>')

        assert "complete it" in out, "the sentence lost its words"

    def test_several_links_each_keep_their_own_url(self):
        out = body_rendered_from(
            '<a href="https://a.example/1">first</a> and '
            '<a href="https://b.example/2">second</a>'
        )

        assert "https://a.example/1" in out
        assert "https://b.example/2" in out

    def test_single_quoted_href_works(self):
        out = body_rendered_from("<a href='https://a.example/1'>x</a>")

        assert "https://a.example/1" in out

    def test_other_attributes_do_not_hide_the_href(self):
        out = body_rendered_from(
            '<a class="btn" href="https://a.example/1" target="_blank">x</a>'
        )

        assert "https://a.example/1" in out


class TestNothingElseChanges:

    def test_calendar_fields_and_follow_up_stay_separate(self):
        out = body_rendered_from(
            '<div>Appointment cancelled</div><table>'
            '<tr><td>When</td><td>October 5, 2 PM</td></tr>'
            '<tr><td>Reason</td><td>Travel changed</td></tr>'
            '</table><p>No follow-up<br class="outlook">required.</p>'
        )

        assert 'When\nOctober 5, 2 PM' in out
        assert 'Reason\nTravel changed' in out
        assert 'Travel changed\nNo follow-up\nrequired.' in out

    def test_calendar_participant_names_and_roles_stay_separate(self):
        out = body_rendered_from(
            '<p><span><span>Alex Example</span></span><span><span>Organizer</span></span></p>'
            '<p><span><span>Sam Example</span></span><span><span>Guest</span></span></p>'
        )

        assert 'Alex Example\nOrganizer' in out
        assert 'Sam Example\nGuest' in out


    def test_a_bare_url_as_link_text_is_not_printed_twice(self):
        """Mail clients often render the URL as its own anchor text."""
        url = "https://a.example/1"
        out = body_rendered_from(f'<a href="{url}">{url}</a>')

        assert out.count(url) == 1, f"printed twice: {out!r}"

    def test_plain_text_mail_is_untouched(self):
        from connectonion.useful_tools.outlook import Outlook

        with patch.dict(os.environ, {"MICROSOFT_SCOPES": "Mail.Read"}, clear=False):
            outlook = Outlook()
            with patch.object(outlook, "_request", return_value={
                "from": {"emailAddress": {"name": "A", "address": "a@example.com"}},
                "toRecipients": [],
                "subject": "s",
                "receivedDateTime": "2026-08-11T00:00:00Z",
                "body": {"contentType": "text",
                         "content": "see <https://a.example/1>"},
            }):
                out = outlook.get_email_body("id")

        assert "see <https://a.example/1>" in out

    def test_styles_are_still_stripped(self):
        out = body_rendered_from("<style>a {color: red}</style><p>hello</p>")

        assert "color: red" not in out
        assert "hello" in out

    def test_markup_is_still_stripped(self):
        out = body_rendered_from('<p class="x">hello <b>there</b></p>')

        assert "<p" not in out and "<b>" not in out
        assert "hello" in out and "there" in out


class TestAnAddressWithoutADoubleSlash:
    """The stripper only spares an address that starts `scheme://`.

    A mailto:, a tel: or a relative link has no `//`, so the tag that carries
    it looked like markup and was deleted — the same loss the class above
    describes, for the addresses that do not look like web links.
    """

    def test_a_mailto_link_keeps_its_target(self):
        out = body_rendered_from('<p>Write to <a href="mailto:ana@example.com">ana</a>.</p>')

        assert "mailto:ana@example.com" in out

    def test_a_tel_link_keeps_its_target(self):
        out = body_rendered_from('<p>Call <a href="tel:+15550100">the office</a>.</p>')

        assert "tel:+15550100" in out

    def test_a_relative_link_keeps_its_target(self):
        out = body_rendered_from(
            '<p>Unsubscribe <a href="/unsubscribe?token=abc">here</a>.</p>'
        )

        assert "/unsubscribe?token=abc" in out

    def test_a_web_link_still_reads_the_same_way(self):
        # The convention does not change for the addresses that already worked.
        out = body_rendered_from(
            '<p>Open <a href="https://example.com/docs">the docs</a>.</p>'
        )

        assert "the docs <https://example.com/docs>" in out
