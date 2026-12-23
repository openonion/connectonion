"""A first run through years of mail that lost its connection goes on where it stopped (#2298)."""

from datetime import datetime, timedelta, timezone
import ssl

import pytest

from connectonion.rem import notebook_db, people_pages
from connectonion.rem.files import Notebook, read_json, state_path
from connectonion.rem.mail_history import TABLE, MailHistory, left_in_words
from connectonion.rem.map import build_map

OWNER = "me@example.org"


def mail(key, year, address, *, sent=False, month=6):
    return {"id": key, "from": OWNER if sent else f"{address.split('@')[0].title()} Lane <{address}>",
            "to": [address if sent else OWNER], "cc": [], "date": f"{year}-{month:02d}-01T00:00:00+00:00",
            "subject": "plans"}


# Old Lane only wrote before 2010; New Lane only after.
MAILS = [mail("o1", 2003, "old@example.net"), mail("o2", 2003, "old@example.net", sent=True, month=7),
         mail("n1", 2021, "new@example.net"), mail("n2", 2021, "new@example.net", sent=True, month=7)]


class Mailbox:
    """Lists by date; `down` is the year before which every listing fails."""

    def __init__(self, mails=MAILS, down=0, error=ssl.SSLError):
        self.mails, self.down, self.error, self.asked = mails, down, error, []

    def my_addresses(self):
        return {OWNER}

    def list_between(self, start, end, limit):
        self.asked.append((start[:10], end[:10]))
        if int(start[:4]) < self.down:
            raise self.error("connection lost")
        return [dict(row) for row in self.mails if start <= row["date"] < end][:limit]


@pytest.fixture(autouse=True)
def _mail_only(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    monkeypatch.setattr("connectonion.rem.map.map_skills", lambda *args, **kwargs: {
        "created": [], "preserved": [], "skills": []})


@pytest.fixture
def root(tmp_path):
    root = tmp_path / "notebook"
    root.mkdir()
    return root


def first_run(root, **clients):
    return build_map(root, {}, clients, days=36500, all_history=True, capture_sources=True)


def people(report):
    return {address for row in report["people"] for address in row.get("addresses", [])}


def night(root, **clients):
    now = datetime.now(timezone.utc)
    return people_pages.correspondents_since(root, clients, since=now - timedelta(days=1))


def test_a_dropped_connection_leaves_the_oldest_years_and_says_which(root):
    report = first_run(root, gmail=Mailbox(down=2010))
    assert people(report) == {"new@example.net"}
    error, = report["errors"]
    assert error["later"] and error["stage"] == "metadata-window" and error["error"] == "SSLError"
    assert left_in_words(root, "gmail").startswith("1970-01-01 to 201")


def test_the_next_night_reads_only_what_was_left_and_makes_the_missing_page(root):
    first_run(root, gmail=Mailbox(down=2010))
    edge = MailHistory(root).unread("gmail")[0][1].date().isoformat()
    box = Mailbox()
    night(root, gmail=box)
    assert all(end <= edge for _, end in box.asked[1:]), "the first listing is the night's own new mail"
    assert left_in_words(root, "gmail") == ""
    assert any("old@example.net" in person["emails"] for person in Notebook(root).people())
    # Counted once each, whichever run listed them, and nothing is asked for again.
    row = next(row for row in read_json(state_path(root, "map.json"), {})["people"]
               if row.get("addresses") == ["old@example.net"])
    assert (row["sent"], row["received"]) == (1, 1)
    again = Mailbox()
    night(root, gmail=again)
    assert len(again.asked) == 1


def test_a_retried_first_run_reuses_the_finished_years_and_counts_everything_once(root):
    first_run(root, gmail=Mailbox(down=2010))
    edge = MailHistory(root).unread("gmail")[0][1]
    box = Mailbox()
    report = first_run(root, gmail=box)
    assert people(report) == {"old@example.net", "new@example.net"} and not report["errors"]
    assert {row["mails"] for row in report["people"] if "mails" in row} == {2}
    assert report["source_inventory"]["mail_observed"] == 4
    today = (datetime.now(timezone.utc) - timedelta(days=1)).date().isoformat()
    assert all(end <= edge.date().isoformat() or start >= today for start, end in box.asked)
    assert MailHistory(root).unread("gmail") == [] and not list(MailHistory(root).kept("gmail"))


def test_a_night_that_fails_too_keeps_its_place_and_does_not_stop_the_round(root):
    first_run(root, gmail=Mailbox(down=2015))
    night(root, gmail=Mailbox(down=2012))
    assert max(row[1] for row in MailHistory(root).unread("gmail")).year in (2012, 2013)
    night(root, gmail=Mailbox())
    assert left_in_words(root, "gmail") == ""


def test_a_day_that_always_times_out_waits_behind_the_rest(root):
    class Slow(Mailbox):
        def list_between(self, start, end, limit):
            if start < "2003-06-02" and end > "2003-06-01":
                self.asked.append((start[:10], end[:10]))
                raise TimeoutError("slow day")
            return super().list_between(start, end, limit)

    report = first_run(root, gmail=Slow())
    assert report["errors"] and all(error["later"] for error in report["errors"])
    unread = MailHistory(root).unread("gmail")
    assert unread and all(row[1] - row[0] <= timedelta(days=1) for row in unread)
    box = Slow()
    night(root, gmail=box)
    assert 1 < len(box.asked) <= 1 + 4 * len(unread), "asked for once a night, not in a loop"
    night(root, gmail=Mailbox())
    assert left_in_words(root, "gmail") == ""


def test_a_night_stops_at_its_time_limit_and_the_next_goes_on(root, monkeypatch):
    first_run(root, gmail=Mailbox(down=2010))
    before = MailHistory(root).unread("gmail")[0][1]
    clock = iter(range(0, 100_000, 50))
    monkeypatch.setattr("time.monotonic", lambda: next(clock))
    night(root, gmail=Mailbox())
    after = MailHistory(root).unread("gmail")[0][1]
    assert after < before and left_in_words(root, "gmail")


def test_a_mailbox_that_answered_nothing_is_still_a_mailbox_to_repair(root):
    report = first_run(root, gmail=Mailbox(down=9999), outlook=Mailbox([]))
    error, = report["errors"]
    assert error["source"] == "gmail" and "later" not in error


def test_a_complete_run_leaves_no_progress_and_a_night_without_any_creates_nothing(root, tmp_path):
    assert not first_run(root, gmail=Mailbox())["errors"]
    assert not list(MailHistory(root).kept("gmail"))
    plain = tmp_path / "plain"
    plain.mkdir()
    assert left_in_words(plain, "gmail") == "" and not notebook_db.path(plain).exists()
    assert not notebook_db.holds(plain, TABLE)
