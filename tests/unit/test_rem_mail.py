"""Mail is a source worked one correspondent at a time: the listing is scanned forward once
into a per-person queue, and a batch is whole people, oldest first, bodies read only then."""

import ssl
from types import SimpleNamespace
from datetime import datetime, timezone

import httpx

import pytest

from connectonion.rem.files import RemError
from connectonion.rem.mail import collect_mail

NOW = datetime(2026, 9, 7, tzinfo=timezone.utc)


@pytest.mark.parametrize('status', [500, 502, 503, 504, 403, 404])
def test_http_listing_errors_retry_only_transient_server_statuses(monkeypatch, status):
    from connectonion.rem import mail as rem_mail
    slept, calls = [], []
    monkeypatch.setattr(rem_mail.time, 'sleep', slept.append)
    error = Exception('provider failure')
    error.resp = SimpleNamespace(status=status)

    class Mail:
        def list_between(self, start, end, limit):
            calls.append(start)
            if len(calls) == 1:
                raise error
            return [{'id': 'one'}]

    start, end = datetime(2026, 9, 1, tzinfo=timezone.utc), NOW
    if status in (403, 404):
        with pytest.raises(Exception, match='provider failure'):
            rem_mail._list_all(Mail(), start, end)
        assert len(calls) == 1 and slept == []
    else:
        assert rem_mail._list_all(Mail(), start, end) == [{'id': 'one'}]
        assert len(calls) == 2 and slept == [2]


@pytest.mark.parametrize('message,status,resp,expected', [
    ('HTTP 503', None, None, 503), ('<HttpError 500 when requesting https://example.com/>', None, None, 500),
    ('HTTP 501', None, None, 501), ('HTTP 504', 403, 502, 403), ('HTTP 504', None, 500, 500),
    ('HTTP 404', None, None, None), ('failure', None, None, None),
])
def test_http_status_uses_provider_attributes_before_message(message, status, resp, expected):
    from connectonion.rem.mail import error_status
    error = Exception(message)
    error.status, error.resp = status, SimpleNamespace(status=resp)
    assert error_status(error) == expected


def test_rem_uses_deferred_full_window_and_lists_each_mail_after_split(monkeypatch):
    from connectonion.rem import mail as rem_mail

    monkeypatch.setattr(rem_mail, "LISTING_LIMIT", 2)
    calls = []

    class Client:
        def list_between(self, start, end, limit):
            raise AssertionError("REM should use its cap-aware listing")

        def list_between_for_rem(self, start, end, limit):
            calls.append((start, end))
            if end[:10] == "2026-09-03":
                return [{"id": "a", "date": "2026-09-01T12:00:00+00:00"}]
            if start[:10] == "2026-09-03":
                return [{"id": "b", "date": "2026-09-04T12:00:00+00:00"}]
            return [{"id": "a"}, {"id": "b"}]

    rows = rem_mail._list_all(Client(), datetime(2026, 9, 1, tzinfo=timezone.utc),
                              datetime(2026, 9, 5, tzinfo=timezone.utc))
    assert {row["id"] for row in rows} == {"a", "b"}
    assert len(calls) == 3


def test_timeout_splits_history_and_preserves_other_days():
    from connectonion.rem.mail import _list_all

    class ReadTimeout(Exception):
        pass

    rows = [{"id": str(day), "date": f"2026-01-{day:02d}T12:00:00+00:00"}
            for day in range(1, 9)]

    class Client:
        def list_between(self, start, end, limit):
            if (datetime.fromisoformat(end) - datetime.fromisoformat(start)).days > 2:
                raise ReadTimeout("wide query")
            if start[:10] <= "2026-01-03" < end[:10]:
                raise ReadTimeout("one day unavailable")
            return [row for row in rows if start <= row["date"] < end][:limit]

    errors = []
    found = _list_all(Client(), datetime(2026, 1, 1, tzinfo=timezone.utc),
                      datetime(2026, 1, 9, tzinfo=timezone.utc),
                      on_error=lambda start, end, error: errors.append((start, end)))
    assert {row["id"] for row in found} == {"1", "2", "4", "5", "6", "7", "8"}
    assert len(errors) == 1 and errors[0][0].date().isoformat() == "2026-01-03"


class FakeMail:
    """The two calls an adapter needs: a date-bounded ascending listing and one body."""

    def __init__(self, messages, me="me@example.com"):
        self.messages = sorted(messages, key=lambda m: m["date"])
        self.me = me
        self.bodies_read = []

    def my_addresses(self):
        return {self.me}

    def list_between(self, start, end, max_results):
        rows = [m for m in self.messages if start <= m["date"] < end]
        return [{k: m[k] for k in ("id", "from", "to", "subject", "date")} for m in rows[:max_results]]

    def get_email_body(self, email_id):
        self.bodies_read.append(email_id)
        m = next(m for m in self.messages if m["id"] == email_id)
        return (f"From: {m['from']}\nTo: {', '.join(m['to'])}\nSubject: {m['subject']}\nDate: {m['date']}\n\n"
                f"--- Email Body ---\n\n{m['body']}")


def mail(i, date, sender="alice@example.com", subject="Aurora", body="Let's use Markdown.", to=("me@example.com",)):
    return {"id": f"m{i}", "from": sender, "to": list(to), "subject": subject, "date": date, "body": body}


def subscription(**overrides):
    return {"id": "outlook", "kind": "outlook", "since": "2026-09-01T00:00:00+00:00",
            "enabled": True, "consented": True, "exclude_automated": True, **overrides}


def references(batch):
    return [item["reference"] for item in batch.items]


def test_mail_is_worked_one_correspondent_at_a_time_oldest_person_first():
    """Alice wrote first, so all of Alice comes before any of Bob, even though Bob's
    mail is older than Alice's second one; Carol does not fit and waits whole."""
    client = FakeMail([mail(1, "2026-09-02T09:00:00+00:00"),
                       mail(2, "2026-09-03T09:00:00+00:00", sender="bob@example.com", subject="Beacon"),
                       mail(3, "2026-09-04T09:00:00+00:00"),
                       mail(4, "2026-09-05T09:00:00+00:00", sender="carol@example.com", subject="Coffee"),
                       mail(5, "2026-09-06T09:00:00+00:00", sender="carol@example.com", subject="Coffee")])
    first = collect_mail(subscription(), {}, 4, 100000, client, now=NOW)
    assert references(first) == ["outlook:m1", "outlook:m3", "outlook:m2"]
    assert [i["correspondent"] for i in first.items] == ["alice@example.com"] * 2 + ["bob@example.com"]
    assert first.items[0]["role"] == "other" and first.items[0]["speaker"] == "alice@example.com"
    assert "Subject: Aurora" in first.items[0]["text"] and "Markdown" in first.items[0]["text"]
    assert all(len(i["source"]) == len("outlook:") + 12 for i in first.items)  # short, readable ids
    assert client.bodies_read == ["m1", "m3", "m2"]  # Carol's bodies are not fetched until her turn
    second = collect_mail(subscription(), first.progress, 4, 100000, client, now=NOW)
    assert references(second) == ["outlook:m4", "outlook:m5"]
    third = collect_mail(subscription(), second.progress, 4, 100000, client, now=NOW)
    assert third.items == [] and sorted(client.bodies_read) == ["m1", "m2", "m3", "m4", "m5"]


def test_the_users_own_mail_is_filed_under_the_person_it_went_to():
    """A sent mail's correspondent is its recipient; Exchange lists the owner's own sent
    mail under a legacy DN rather than an address, and that is still the user."""
    client = FakeMail([mail(1, "2026-09-02T09:00:00+00:00"),
                       mail(2, "2026-09-02T10:00:00+00:00", sender="me@example.com", to=("alice@example.com",),
                            body="Agreed, Markdown."),
                       mail(3, "2026-09-02T11:00:00+00:00", sender="/o=first organization/cn=recipients/cn=0003",
                            to=("bob@example.com", "me@example.com"), subject="Beacon", body="Sent from Outlook.")])
    batch = collect_mail(subscription(), {}, 10, 100000, client, now=NOW)
    by_id = {i["reference"]: i for i in batch.items}
    assert by_id["outlook:m2"]["role"] == "user" and by_id["outlook:m2"]["correspondent"] == "alice@example.com"
    assert by_id["outlook:m3"]["role"] == "user" and by_id["outlook:m3"]["correspondent"] == "bob@example.com"
    assert references(batch) == ["outlook:m1", "outlook:m2", "outlook:m3"]


def test_a_correspondent_larger_than_a_batch_is_sliced_oldest_first():
    """A person is split across batches only when they alone are more than a batch;
    otherwise the batch closes and they get the next one whole."""
    client = FakeMail([mail(i, f"2026-09-0{i}T09:00:00+00:00") for i in range(1, 6)]
                      + [mail(9, "2026-09-01T08:00:00+00:00", sender="bob@example.com")])
    first = collect_mail(subscription(), {}, 2, 100000, client, now=NOW)
    assert references(first) == ["outlook:m9"]  # Bob is whole; Alice does not fit beside him
    second = collect_mail(subscription(), first.progress, 2, 100000, client, now=NOW)
    assert references(second) == ["outlook:m1", "outlook:m2"]  # Alice alone exceeds a batch: oldest slice
    third = collect_mail(subscription(), second.progress, 2, 100000, client, now=NOW)
    assert references(third) == ["outlook:m3", "outlook:m4"]
    fourth = collect_mail(subscription(), third.progress, 2, 100000, client, now=NOW)
    assert references(fourth) == ["outlook:m5"]


def test_new_mail_after_a_sync_joins_its_correspondent_next_time():
    client = FakeMail([mail(1, "2026-09-02T09:00:00+00:00")])
    first = collect_mail(subscription(), {}, 10, 100000, client, now=datetime(2026, 9, 3, tzinfo=timezone.utc))
    assert references(first) == ["outlook:m1"]
    client.messages.append(mail(2, "2026-09-04T09:00:00+00:00", body="Second thoughts."))
    client.messages.append(mail(3, "2026-09-04T10:00:00+00:00", sender="bob@example.com"))
    second = collect_mail(subscription(), first.progress, 10, 100000, client, now=NOW)
    assert references(second) == ["outlook:m2", "outlook:m3"]
    assert second.items[0]["correspondent"] == "alice@example.com"
    assert sorted(client.bodies_read) == ["m1", "m2", "m3"]  # nothing is fetched twice


def test_same_second_mails_are_not_lost_or_repeated():
    same = "2026-09-02T09:00:00+00:00"
    client = FakeMail([mail(1, same), mail(2, same), mail(3, same)])
    first = collect_mail(subscription(), {}, 2, 100000, client, now=NOW)
    second = collect_mail(subscription(), first.progress, 2, 100000, client, now=NOW)
    assert sorted(references(first) + references(second)) == ["outlook:m1", "outlook:m2", "outlook:m3"]


def test_automated_senders_are_skipped_unless_asked_for():
    client = FakeMail([mail(1, "2026-09-02T09:00:00+00:00", sender="no-reply@airbnb.com", subject="Reservation"),
                       mail(2, "2026-09-02T10:00:00+00:00", sender="notification@github.com"),
                       mail(3, "2026-09-02T11:00:00+00:00", sender="bob@example.com"),
                       mail(4, "2026-09-02T12:00:00+00:00", sender="automated@airbnb.com"),
                       mail(5, "2026-09-02T13:00:00+00:00", sender="weshine@substack.com"),
                       mail(6, "2026-09-02T14:00:00+00:00", sender="sfvibe@mail.beehiiv.com")])
    batch = collect_mail(subscription(), {}, 10, 100000, client, now=NOW)
    assert references(batch) == ["outlook:m3"]
    assert client.bodies_read == ["m3"]  # skipped mail is never fetched
    everything = collect_mail(subscription(exclude_automated=False), {}, 10, 100000, client, now=NOW)
    assert len(everything.items) == 6


def test_lookback_and_body_limit_are_honoured():
    client = FakeMail([mail(1, "2026-08-01T09:00:00+00:00"), mail(2, "2026-09-02T09:00:00+00:00", body="x" * 5000)])
    batch = collect_mail(subscription(), {}, 10, 1500, client, now=NOW)
    assert references(batch) == ["outlook:m2"]  # August is before `since`
    assert "truncated" in batch.items[0]["text"] and len(batch.items[0]["text"]) < 1500


def test_unconsented_mail_is_never_listed():
    client = FakeMail([mail(1, "2026-09-02T09:00:00+00:00")])
    with pytest.raises(RemError):
        collect_mail(subscription(consented=False), {}, 10, 100000, client, now=NOW)
    assert client.bodies_read == []


def test_quoted_reply_chains_are_cut_off():
    """A reply carries the whole thread below it; the maintainer already saw those mails."""
    from connectonion.rem.mail import strip_quoted
    body = ("Thanks Alice, Friday works.\n\nBest,\nEllis\n\n"
            "On Tue, 2 Sep 2026 at 09:00, Alice Chen <alice@example.com> wrote:\n> Can we do Friday?\n> ...")
    assert strip_quoted(body).strip() == "Thanks Alice, Friday works.\n\nBest,\nEllis"
    outlook = "Agreed.\n\n________________________________\nFrom: Alice <alice@example.com>\nSent: Tuesday\nSubject: Re: Aurora\n\nCan we?"
    assert strip_quoted(outlook).strip() == "Agreed."
    assert strip_quoted("No quote here.") == "No quote here."
    client = FakeMail([mail(1, "2026-09-02T09:00:00+00:00", body=body)])
    batch = collect_mail(subscription(), {}, 10, 100000, client, now=NOW)
    assert "Can we do Friday" not in batch.items[0]["text"] and "Friday works" in batch.items[0]["text"]


def test_quotes_are_cut_even_when_the_client_flattened_the_body_to_one_line():
    """Outlook's HTML-to-text turns a mail into one long line, so `^From: … Sent:` and
    `wrote:$` never matched and every reply carried the whole thread beneath it."""
    from connectonion.rem.mail import strip_quoted
    flat = ("Hi Ellis,I'm connecting you with Ines and Odette.Thank you,Rowan Ashdown UNSW Global Program Manager"
            "From: Rowan Ashdown <rowan.ashdown@unsw.edu.au>Sent: 10 July 2026 11:56To: ellis Subject: US Students Dear Ellis,Thank you for your interest")
    assert strip_quoted(flat).endswith("Program Manager") and "Dear Ellis,Thank you for your interest" not in strip_quoted(flat)
    flat2 = "Agreed, Friday works. On Tue, 2 Sep 2026 at 09:00, Alice Chen <alice@example.com> wrote: Can we do Friday?"
    assert strip_quoted(flat2).strip() == "Agreed, Friday works."


def test_an_outlook_quote_header_on_its_own_lines_is_cut():
    """Margot's reply (2026-10-05) quoted Colin's mail under `From:` and `Sent:` on two
    lines with no rule above them; his signature, LinkedIn and office line stayed in
    her text and landed on her page, Tess's and Rowan's (#2349)."""
    from connectonion.rem.mail import strip_quoted
    body = ("Dear Ellis,\nAll slots are allocated.\nThanks and warm regards,\nMargot\nMargot Duval\n"
            "Program Coordinator\nFrom: Ellis y <ellis@example.com>\nSent: Friday, 2 October 2026 18:40\n"
            "To: Colin Drake <colin@example.edu>\nSubject: RE: Invitation\nHi Colin,\nCheers,\nEllis\n"
            "From: Colin Drake <colin@example.edu>\nSent: Thursday\nKind regards,\nColin\nColin Drake\n"
            "https://www.linkedin.com/in/colin-drake-/")
    assert strip_quoted(body).rstrip().endswith("Program Coordinator")
    header = "From: Margot <c@example.edu>\nTo: ellis@example.com\nSubject: Re: x\nDate: 2026-10-05\n\nHello"
    assert strip_quoted(header) == header
    apple = ("No, I have not.\nBest,\nEllis\nFrom: Colin Drake <colin@example.edu>\nDate: Tuesday, March 31\n"
             "To: ellis\nCc: Rowan Ashdown <rowan@example.edu>\nSubject: Decent Capital?\nT: +61 2 9000 0157")
    assert strip_quoted(apple).rstrip().endswith("Ellis")
    forward = "\n\nFrom: Nikhil Bhatt\nSent: Tuesday\nSubject: Ellis <> SFz\nWhere: Bondi Junction station"
    assert strip_quoted(forward) == forward


def test_signature_link_noise_is_dropped():
    """Booking links and newsletter links in signatures are tokens, not facts."""
    from connectonion.rem.mail import strip_noise
    body = ("Thanks,Rowan Ashdown Subscribe to Our Fortnightly Newsletter <https://unswfounders.typeform.com/newsletter>"
            "https://outlook.office.com/bookwithme/user/34b2cc480b9d4541a2f837bc47adae32@unsw.edu.au?anonymous&ismsaljsauthenabled&ep=bwmEmailSignature"
            "Book a time <https://outlook.office.com/bookwithme/user/34b2cc480b9d4541a2f837bc47adae32@unsw.edu.au?anonymous>with me")
    cleaned = strip_noise(body)
    assert "bookwithme" not in cleaned and "typeform" not in cleaned
    assert "Rowan Ashdown" in cleaned and "Book a time" in cleaned
    assert strip_noise("see https://example.com/docs for details") == "see https://example.com/docs for details"


def test_one_correspondent_can_be_pulled_on_its_own():
    """"Sync my mail with Rowan" is the most natural thing to ask for and there was no
    way to say it. The queue is already per person, so the ask is a filter on whose
    turn it is -- and everyone else keeps their place for the next pass."""
    client = FakeMail([mail(1, "2026-09-02T09:00:00+00:00"),
                       mail(2, "2026-09-03T09:00:00+00:00", sender="bob@example.com", subject="Beacon"),
                       mail(3, "2026-09-04T09:00:00+00:00")])
    batch = collect_mail(subscription(), {}, 10, 100000, client, now=NOW, only="alice@example.com")
    assert references(batch) == ["outlook:m1", "outlook:m3"]
    assert client.bodies_read == ["m1", "m3"]  # Bob's body is never fetched
    rest = collect_mail(subscription(), batch.progress, 10, 100000, client, now=NOW)
    assert references(rest) == ["outlook:m2"]  # Bob was not consumed, only passed over


def test_a_correspondent_can_be_named_by_part_of_their_address():
    client = FakeMail([mail(1, "2026-09-02T09:00:00+00:00", sender="Rowan Ashdown <rowan.ashdown@unsw.edu.au>")])
    batch = collect_mail(subscription(), {}, 10, 100000, client, now=NOW, only="rowan")
    assert references(batch) == ["outlook:m1"]
    assert collect_mail(subscription(), {}, 10, 100000, client, now=NOW, only="nobody").items == []


class NewestFirstMail(FakeMail):
    """Gmail's search returns the newest matches, so its cap keeps the recent end."""

    def list_between(self, start, end, max_results):
        rows = [m for m in self.messages if start <= m["date"] < end][-max_results:]
        return [{k: m[k] for k in ("id", "from", "to", "subject", "date")} for m in rows]


@pytest.mark.parametrize("client_class", [FakeMail, NewestFirstMail])
def test_a_week_with_more_mail_than_one_listing_holds_loses_none_of_it(client_class):
    """250 mails in one week against a 200-row listing: the 50 past the cap were
    dropped for good, because the scan moved on to the next week regardless."""
    messages = [mail(i, f"2026-09-02T{i // 60:02d}:{i % 60:02d}:00+00:00", sender=f"p{i}@example.com")
                for i in range(250)]
    batch = collect_mail(subscription(), {}, 1, 100000, client_class(messages), now=NOW)
    queued = {row["id"] for rows in batch.progress["pending"].values() for row in rows}
    queued |= {item["reference"].split(":", 1)[1] for item in batch.items}
    assert queued == {f"m{i}" for i in range(250)}


def test_a_second_more_crowded_than_one_listing_fails_loudly_rather_than_dropping_mail():
    messages = [mail(i, "2026-09-02T09:00:00+00:00", sender=f"p{i}@example.com") for i in range(201)]
    with pytest.raises(RemError, match="more than 200"):
        collect_mail(subscription(), {}, 1, 100000, FakeMail(messages), now=NOW)


@pytest.mark.parametrize("dropped", [ssl.SSLError("EOF occurred in violation of protocol"),
                                     ConnectionResetError(54, "Connection reset by peer"),
                                     httpx.ReadError("connection closed")])
def test_a_dropped_connection_is_asked_again_with_backoff(monkeypatch, dropped):
    """2026-10-20: one Gmail SSLError in the 13th week stopped a first init after 33 minutes."""
    from connectonion.rem import mail as rem_mail
    slept = []
    monkeypatch.setattr(rem_mail.time, "sleep", slept.append)
    calls = []

    class Client:
        def list_between(self, start, end, limit):
            calls.append(start)
            if len(calls) < 3:
                raise dropped
            return [{"id": "a"}]

    rows = rem_mail._list_all(Client(), datetime(2026, 9, 1, tzinfo=timezone.utc),
                              datetime(2026, 9, 8, tzinfo=timezone.utc))
    assert rows == [{"id": "a"}] and len(calls) == 3 and slept == [2, 4]


def test_a_connection_that_stays_down_or_an_auth_error_still_fails(monkeypatch):
    from connectonion.rem import mail as rem_mail
    monkeypatch.setattr(rem_mail.time, "sleep", lambda seconds: None)
    calls = []

    class Down:
        def list_between(self, start, end, limit):
            calls.append(start)
            raise ConnectionResetError(54, "Connection reset by peer")

    with pytest.raises(ConnectionResetError):
        rem_mail._list_all(Down(), datetime(2026, 9, 1, tzinfo=timezone.utc), datetime(2026, 9, 8, tzinfo=timezone.utc))
    assert len(calls) == rem_mail.LISTING_ATTEMPTS

    class Denied:
        def list_between(self, start, end, limit):
            calls.append(start)
            raise PermissionError("401 unauthorized")

    calls.clear()
    with pytest.raises(PermissionError):
        rem_mail._list_all(Denied(), datetime(2026, 9, 1, tzinfo=timezone.utc), datetime(2026, 9, 8, tzinfo=timezone.utc))
    assert len(calls) == 1


@pytest.mark.parametrize("gone", ["gmail", "outlook"])
def test_a_message_deleted_from_the_mailbox_leaves_the_queue_instead_of_blocking_it(gone):
    """A queued mail deleted before its turn answered 404 on every sync and the
    whole mailbox stopped being read; it now leaves the queue and the rest are read."""
    from googleapiclient.errors import HttpError
    from connectonion.provider_credentials import ProviderCredentialError

    class Deleted(FakeMail):
        def get_email_body(self, email_id):
            if email_id == "m1":
                if gone == "gmail":
                    raise HttpError(SimpleNamespace(status=404, reason="Not Found"), b"{}")
                raise ProviderCredentialError("provider_unavailable", "Microsoft Graph API error (HTTP 404).",
                                              "co outlook inbox", status=404)
            return super().get_email_body(email_id)

    client = Deleted([mail(1, "2026-09-02T09:00:00+00:00"), mail(2, "2026-09-03T09:00:00+00:00")])
    batch = collect_mail(subscription(), {}, 10, 100000, client, now=NOW)
    assert references(batch) == ["outlook:m2"]
    assert all(row["id"] != "m1" for rows in batch.progress["pending"].values() for row in rows)


def test_a_mailbox_error_other_than_a_deleted_message_still_fails_the_read():
    from googleapiclient.errors import HttpError

    class Down(FakeMail):
        def get_email_body(self, email_id):
            raise HttpError(SimpleNamespace(status=503, reason="Backend Error"), b"{}")

    with pytest.raises(HttpError):
        collect_mail(subscription(), {}, 10, 100000, Down([mail(1, "2026-09-02T09:00:00+00:00")]), now=NOW)


@pytest.mark.parametrize('subject', ['Invoice 42', 'Receipt for pilot', 'Tax invoice', 'ABN details',
                                    'Billing update', 'Payment received'])
def test_org_mail_admits_domain_billing_notices(subject):
    from connectonion.rem.mail import org_mail
    row = {'from': 'billing@lantern.example', 'to': ['me@example.org'], 'subject': subject}
    assert org_mail(row, ['lantern.example'], {'me@example.org'}, {'billing@lantern.example'}, set(), set())


@pytest.mark.parametrize('sender,subject', [('billing@other.example', 'Invoice for lantern.example'),
    ('billing@lantern.example', 'News from our team'), ('billing@notlantern.example', 'Payment received'),
    ('billing@lantern.example', 'Cabinet updates')])
def test_org_mail_does_not_admit_unrelated_notices(sender, subject):
    from connectonion.rem.mail import org_mail
    row = {'from': sender, 'to': ['me@lantern.example'], 'subject': subject}
    assert not org_mail(row, ['lantern.example'], {'me@lantern.example'}, {sender}, set(), set())


def test_collect_keeps_every_header_it_listed_for_the_ledger():
    """#3693: the scan lists every mail of the window; the ledger keeps those headers, also of a sender
    the queue skips, so an investigation can answer from them instead of listing the mailbox again."""
    client = FakeMail([mail(1, "2026-09-02T09:00:00+00:00"),
                       mail(2, "2026-09-03T09:00:00+00:00", sender="noreply@shop.example", subject="Receipt")])
    batch = collect_mail(subscription(), {}, 10, 100000, client, now=NOW)
    assert references(batch) == ["outlook:m1"]                        # the queue still skips the automated sender
    assert sorted(row["id"] for row in batch.listed) == ["m1", "m2"]  # the ledger keeps both
    assert batch.listed_window == (datetime(2026, 9, 1, tzinfo=timezone.utc), NOW)
    # The next scan starts where the cursor stopped (the last mail listed), so the windows join without a hole.
    again = collect_mail(subscription(), batch.progress, 10, 100000, client, now=NOW)
    assert again.listed_window == (datetime(2026, 9, 3, 9, tzinfo=timezone.utc), NOW)
