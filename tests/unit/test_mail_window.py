"""A date window is the unit every mail sweep actually wants."""

from datetime import datetime, timedelta, timezone

import pytest

from connectonion.cli.commands.mail_window import (
    CHUNK, LISTING_FIELDS, NUMBERED_ROWS, numbered_window, parse_since, parse_until,
    window_listing,
)


class FakeMailbox:
    """Answers list_between and records what it was asked for."""

    def __init__(self, per_call=2):
        self.calls, self.per_call = [], per_call

    def list_between(self, start, end, max_results):
        self.calls.append((start, end, max_results))
        return [{"id": f"{len(self.calls)}-{i}", "from": "a@b.c", "to": ["me@x.y"],
                 "date": f"{start[:10]}T0{i}:00:00Z", "subject": "s", "unread": False,
                 "body": "should not be printed"}
                for i in range(min(self.per_call, max_results))]


def test_a_relative_window_is_read_as_a_span_ending_now():
    for value, days in (("30d", 30), ("2w", 14), ("6m", 180), ("1y", 365), (" 3 d ", 3)):
        gap = datetime.now(timezone.utc) - parse_since(value)
        assert abs(gap - timedelta(days=days)) < timedelta(minutes=1), value


def test_a_plain_date_is_read_as_that_date_in_utc():
    assert parse_since("2026-06-01") == datetime(2026, 6, 1, tzinfo=timezone.utc)
    assert parse_since("2026-06-01T09:30:00Z").hour == 9


def test_an_unreadable_window_says_what_would_work():
    with pytest.raises(ValueError) as caught:
        parse_since("last week")
    assert "30d" in str(caught.value) and "2026-06-01" in str(caught.value)


def test_until_defaults_to_now():
    assert (datetime.now(timezone.utc) - parse_until(None)) < timedelta(minutes=1)


def test_the_window_is_walked_a_week_at_a_time_from_the_recent_end():
    """One call for a long span comes back silently truncated by the provider.

    Walked backwards, and the direction is not cosmetic: the walk stops as soon
    as the cap is full, so whichever end it starts from is the end the caller
    keeps. Starting at `since` answered "the last 30 days" with mail from a
    month ago and nothing since.
    """
    box = FakeMailbox()
    window_listing(box, "21d", None, last=100)
    assert len(box.calls) == 3
    starts = [call[0][:10] for call in box.calls]
    assert starts == sorted(starts, reverse=True)        # backwards, newest first
    assert box.calls[0][0] == box.calls[1][1]            # contiguous, no gap


def test_the_cap_is_honoured_and_stops_the_walk_early():
    box = FakeMailbox(per_call=5)
    rows = window_listing(box, "90d", None, last=7)
    assert len(rows) == 7
    assert sum(call[2] for call in box.calls) <= 7 + 5   # never asks for more than it needs


def test_results_come_back_oldest_first():
    rows = window_listing(FakeMailbox(), "14d", None, last=100)
    assert [row["date"] for row in rows] == sorted(row["date"] for row in rows)


def test_a_backwards_window_is_refused_rather_than_returning_nothing():
    with pytest.raises(ValueError) as caught:
        window_listing(FakeMailbox(), "2026-09-01", "2026-06-01", last=10)
    assert "earlier" in str(caught.value)


class BusyMailbox:
    """A mailbox with one message an hour, which honours the newest-first flag.

    The real failure needed a mailbox with more mail in the window than the cap,
    which `FakeMailbox` never had: it answers a fixed two per call regardless of
    what is actually there, so the wrong half was indistinguishable from the
    right one.
    """

    def __init__(self):
        self.asked_newest_first = []

    def list_between(self, start, end, max_results, newest_first=False):
        self.asked_newest_first.append(newest_first)
        first, last_ = datetime.fromisoformat(start), datetime.fromisoformat(end)
        hours, rows = [], []
        moment = first.replace(minute=0, second=0, microsecond=0)
        while moment < last_:
            hours.append(moment)
            moment += timedelta(hours=1)
        kept = sorted(hours, reverse=True)[:max_results] if newest_first else hours[:max_results]
        for moment in sorted(kept):
            rows.append({"id": moment.isoformat(), "from": "a@b.c", "to": ["me@x.y"],
                         "date": moment.isoformat(), "subject": "s", "unread": False})
        return rows


def test_a_capped_window_keeps_the_newest_not_the_oldest():
    # The 1.8.6 bug, on a real mailbox: `--since 30d -n 10` answered with ten
    # messages from a month ago, the newest of them three weeks stale, and
    # nothing said the rest existed.
    box = BusyMailbox()

    rows = window_listing(box, "30d", None, last=10)

    assert len(rows) == 10
    newest = datetime.fromisoformat(rows[-1]["date"])
    assert datetime.now(timezone.utc) - newest < timedelta(days=1), rows[-1]["date"]
    assert all(box.asked_newest_first), box.asked_newest_first


def test_a_window_that_had_to_be_cut_says_so_on_stderr(capsys):
    # stdout stays exactly one JSON array for whoever is parsing it; the person
    # and anything reading stderr still find out it is a partial answer.
    window_listing(BusyMailbox(), "30d", None, last=10)

    captured = capsys.readouterr()
    err = " ".join(captured.err.split())  # the console wraps at the terminal width
    assert "there may be more" in err and "drop -n" in err
    assert captured.out == ""


def test_a_window_that_fit_says_nothing(capsys):
    window_listing(BusyMailbox(), "2d", None, last=500)

    assert capsys.readouterr().err == ""


def test_a_provider_that_does_not_know_the_flag_still_works():
    # FakeMailbox takes no newest_first; older callers of list_between do not
    # pass one either, and neither should have to grow a parameter to be listed.
    box = FakeMailbox()                       # its list_between takes three arguments

    rows = window_listing(box, "21d", None, last=4)

    assert len(rows) == 4
    assert len(box.calls) == 2                # two chunks of two, then the cap


def test_json_carries_the_listing_fields_and_not_the_body(capsys):
    from connectonion.cli.commands.mail_window import print_json_listing
    import json

    print_json_listing(window_listing(FakeMailbox(), "7d", None, last=2))
    rows = json.loads(capsys.readouterr().out)
    assert rows and all(set(row) <= set(LISTING_FIELDS) for row in rows)
    assert all("body" not in row for row in rows)
    assert rows[0]["to"] == ["me@x.y"]      # recipients survive, which is why it exists


class DenseMailbox:
    """A message every `every`, more than one provider call holds in a week.

    Answers like the real providers: at most `max_results`, the newest of the
    span when it has to choose, handed back oldest first.
    """

    def __init__(self, every=timedelta(minutes=10)):
        self.every, self.calls = every, []

    def list_between(self, start, end, max_results, newest_first=False):
        self.calls.append((start, end, max_results))
        first, last_ = datetime.fromisoformat(start), datetime.fromisoformat(end)
        epoch = datetime(2020, 1, 1, tzinfo=timezone.utc)
        steps = -(-(first - epoch) // self.every)          # first tick at or after start
        moment, ticks = epoch + steps * self.every, []
        while moment < last_:
            ticks.append(moment)
            moment += self.every
        kept = ticks[-max_results:] if newest_first else ticks[:max_results]
        return [{"id": t.isoformat(), "date": t.isoformat(), "from": "a@b.c",
                 "subject": "s", "unread": False} for t in kept]

    def expected(self, since, until):
        return self.list_between(since.isoformat(), until.isoformat(), 10**9, True)


def test_no_count_with_a_window_is_the_whole_window(capsys):
    # #4048: `co gmail inbox --since 7d` printed ten mails, because -n's
    # default of 10 still applied to a flag documented as "everything".
    until = datetime(2026, 12, 22, tzinfo=timezone.utc)
    box = DenseMailbox()

    rows = window_listing(box, "2026-12-01", until.isoformat())

    expected = box.expected(datetime(2026, 12, 1, tzinfo=timezone.utc), until)
    assert len(expected) == 21 * 24 * 6 > 3 * CHUNK
    assert [row["id"] for row in rows] == [row["id"] for row in expected]
    assert capsys.readouterr().err == ""


def test_a_week_with_more_than_one_call_holds_is_split_not_cut():
    # Before, a full answer moved the walk on to the week before, silently
    # dropping everything older than the newest CHUNK in that week.
    box = DenseMailbox()

    rows = window_listing(box, "2026-12-15", "2026-12-22")

    assert len(rows) == 7 * 24 * 6
    asked = [(start, end) for start, end, _ in box.calls]
    assert asked[0] == ("2026-12-15T00:00:00+00:00", "2026-12-22T00:00:00+00:00")
    assert asked[1] == ("2026-12-18T12:00:00+00:00", "2026-12-22T00:00:00+00:00")  # newer half first


def test_a_count_still_caps_and_keeps_the_newest_across_a_split(capsys):
    until = datetime(2026, 12, 22, tzinfo=timezone.utc)
    box = DenseMailbox()

    rows = window_listing(box, "2026-12-01", until.isoformat(), last=CHUNK + 50)

    expected = box.expected(datetime(2026, 12, 1, tzinfo=timezone.utc), until)
    assert [row["id"] for row in rows] == [row["id"] for row in expected[-(CHUNK + 50):]]
    # The console wraps at the terminal width, so compare the words only.
    assert "there may be more" in " ".join(capsys.readouterr().err.split())


def test_a_burst_too_dense_to_split_is_kept_and_reported(capsys):
    # More than CHUNK messages inside two seconds cannot be told apart by any
    # window the providers take; the walk keeps what came back, says so, and
    # still reaches the rest of the window rather than splitting forever.
    moment = datetime(2026, 12, 21, 9, 30, tzinfo=timezone.utc)

    class Burst:
        """CHUNK + 100 messages stamped with the same second, and nothing else."""
        calls = 0

        def list_between(self, start, end, max_results, newest_first=False):
            Burst.calls += 1
            if not datetime.fromisoformat(start) <= moment < datetime.fromisoformat(end):
                return []
            return [{"id": str(i), "date": moment.isoformat()} for i in range(CHUNK + 100)][:max_results]

    rows = window_listing(Burst(), "2026-12-20", "2026-12-22")

    assert len(rows) == CHUNK and Burst.calls < 100
    # The console wraps at the terminal width, so compare the words only.
    assert "Next: list a narrower window" in " ".join(capsys.readouterr().err.split())


def test_a_numbered_listing_takes_the_whole_window_when_it_fits():
    box = DenseMailbox(every=timedelta(hours=1))

    rows = numbered_window(box, "2026-12-01", "2026-12-15", None)

    assert len(rows) == 14 * 24 <= NUMBERED_ROWS


def test_a_numbered_listing_refuses_a_window_it_cannot_number(capsys):
    # A listing file keeps 500 ids, so row 501 could never be read. Refused
    # after asking for one row more than fits, not after reading all of it.
    box = DenseMailbox()

    with pytest.raises(ValueError) as caught:
        numbered_window(box, "2026-01-01", "2026-12-22", None)

    message = str(caught.value)
    assert "--json" in message and f"-n {NUMBERED_ROWS}" in message
    assert sum(asked for _, _, asked in box.calls) < 10 * NUMBERED_ROWS
    assert capsys.readouterr().err == ""


def test_a_numbered_listing_with_a_count_is_capped_not_refused():
    rows = numbered_window(DenseMailbox(), "2026-01-01", "2026-12-22", 20)

    assert len(rows) == 20


def test_until_alone_is_the_newest_before_it(capsys):
    # `--until 2026-12-01` was ignored: the listing showed today's mail.
    until = datetime(2026, 12, 1, tzinfo=timezone.utc)
    box = DenseMailbox()

    rows = window_listing(box, None, until.isoformat(), last=CHUNK + 50)

    expected = box.expected(until - timedelta(days=7), until)
    assert [row["id"] for row in rows] == [row["id"] for row in expected[-(CHUNK + 50):]]
    assert capsys.readouterr().err == ""


def test_until_alone_does_not_walk_an_empty_mailbox_week_by_week():
    box = FakeMailbox(per_call=0)

    assert window_listing(box, None, "2026-12-01", last=10) == [] and len(box.calls) == 1


def test_what_the_caller_filters_on_reaches_a_provider_without_the_newest_flag():
    class Filtered(FakeMailbox):
        def list_between(self, start, end, max_results, *, unread):
            assert unread is True
            return super().list_between(start, end, max_results)

    assert len(window_listing(Filtered(), "2d", None, unread=True)) == 2
