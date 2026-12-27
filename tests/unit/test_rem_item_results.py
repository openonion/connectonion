"""Every new mail and message ends in a result: written to a page, not needed with a reason, or read again (#2835)."""

from datetime import datetime, timedelta, timezone
import json

import pytest

from connectonion.rem import extract, item_results, native_round, service
from connectonion.rem.config import prepare, read_config
from connectonion.rem.files import Notebook, state_path, write_json

NOW = datetime.now(timezone.utc)


def item(n, address="ada@example.org", text=None, kind="gmail"):
    return {"role": "other", "speaker": address, "correspondent": address, "text": text or f"Message {n}",
            "timestamp": NOW.isoformat(), "source": f"{kind}:{n:012x}", "project": "", "subject": "plans"}


def ids(items):
    return [row["source"] for row in items]


@pytest.fixture
def root(tmp_path):
    prepare(tmp_path / "rem")
    return tmp_path / "rem"


def page(root, record, title, *, emails="", cites=(), investigated=True):
    status = "investigated 2026-12-20" if investigated else "not investigated yet"
    Notebook(root).write(record, f"# {title}\n\nInvestigation: {status}\nEmail: {emails}\n\n## Sources\n"
                         + "".join(f"- [{n}] {source}\n" for n, source in enumerate(cites, 1)))


def result(root, source):
    row = item_results._rows(root, f"SELECT result, pages, reason, tries, item FROM {item_results.TABLE} WHERE source=?",
                             source)
    return (row[0][0], json.loads(row[0][1]), row[0][2], row[0][3], row[0][4]) if row else None


def rested(root):
    with item_results.mail_store._open(root, write=True) as db:
        db.execute(f"UPDATE {item_results.TABLE} SET at='2026-01-01T00:00:00+00:00'")


def test_each_item_of_a_batch_gets_its_own_result(root):
    batch = [item(n) for n in range(5)] + [item(9, "new@example.net")]
    page(root, "people/ada.md", "Ada Lane", emails="ada@example.org", cites=[batch[0]["source"]])
    page(root, "people/new.md", "New Person", emails="new@example.net", investigated=False)
    page(root, "projects/harbour.md", "Harbour")
    counts = item_results.settle(root, "gmail", batch, pages=["people/ada.md"],
                                 notes=f"- A fact. ({batch[0]['source']})\n\n## Not kept\n- {batch[1]['source']} — an advert",
                                 said=[{"sources": [batch[2]["source"]], "page": "", "reason": "a delivery notice"},
                                       {"sources": [batch[3]["source"]], "page": "projects/harbour.md", "reason": "moves it"}])
    assert counts == {"written": 1, "not_needed": 2, "waiting": 2, "to_investigate": 1}
    assert result(root, batch[0]["source"])[:2] == ("written", ["people/ada.md"])
    assert result(root, batch[1]["source"])[:3] == ("not_needed", [], "an advert")
    assert result(root, batch[2]["source"])[2] == "a delivery notice"
    assert result(root, batch[3]["source"])[:2] == ("waiting", ["projects/harbour.md"])
    assert result(root, batch[4]["source"])[:2] == ("waiting", ["people/ada.md"])
    assert result(root, batch[5]["source"])[:2] == ("to_investigate", ["people/new.md"])


def test_a_waiting_item_comes_back_later_and_at_most_three_times(root):
    mail = item(1)
    page(root, "people/ada.md", "Ada Lane", emails="ada@example.org")
    for tries in (1, 2):
        item_results.settle(root, "gmail", [mail])
        assert item_results.waiting(root, "gmail", 20, 100_000) == ([], {}), "not in the same round"
        rested(root)
        assert item_results.waiting(root, "gmail", 20, 100_000) == ([mail], {mail["source"]: "people/ada.md"})
        assert result(root, mail["source"])[3] == tries
    item_results.settle(root, "gmail", [mail])
    rested(root)
    assert item_results.waiting(root, "gmail", 20, 100_000) == ([], {})
    assert result(root, mail["source"])[0] == "no_result" and result(root, mail["source"])[4] is None


def test_an_item_a_later_investigation_wrote_is_not_read_again(root):
    mail = item(1)
    item_results.settle(root, "gmail", [mail])
    page(root, "people/ada.md", "Ada Lane", cites=[mail["source"]])
    rested(root)
    assert item_results.waiting(root, "gmail", 20, 100_000) == ([], {})
    assert result(root, mail["source"])[:2] == ("written", ["people/ada.md"])


def test_a_made_up_page_or_a_broken_file_is_no_answer(root, tmp_path):
    mail = item(1)
    item_results.settle(root, "gmail", [mail], said=[{"sources": [mail["source"]], "page": "../../x.md", "reason": "r"}])
    assert result(root, mail["source"])[:2] == ("not_needed", [])
    (tmp_path / "items.json").write_text("not json")
    assert item_results.answers(tmp_path) == []
    (tmp_path / "items.json").write_text('[{"sources": "x"}, {"sources": ["a"], "reason": ""}, 4]')
    assert item_results.answers(tmp_path) == []


def test_the_digest_says_why_and_the_page_writer_does_not_read_that_part(root, tmp_path):
    notes = "Nothing worth keeping.\n\n## Not kept\n- gmail:aaaaaaaaaaaa, gmail:bbbbbbbbbbbb — adverts\n"
    assert extract.kept_nothing(notes) and extract.kept_nothing(extract.NOTHING)
    assert item_results.not_kept(notes) == {"gmail:aaaaaaaaaaaa": "adverts", "gmail:bbbbbbbbbbbb": "adverts"}
    made = extract.extraction_item("## People\n- Ada. (gmail:1)\n\n## Not kept\n- gmail:2 — advert", [item(1), item(2)])
    assert "Not kept" not in made["text"] and "Ada" in made["text"]
    config = read_config(root)
    asked = extract.prepare([item(1)], config, "gmail", root=root, directory=tmp_path, account=True)["prompt"]
    assert "## Not kept" in asked
    assert "## Not kept" not in extract.prepare([item(1)], config, "gmail", root=root, directory=tmp_path)["prompt"]


# ---- whole batches -------------------------------------------------------------------------------------------

class Mailbox:
    def __init__(self, mails):
        self.mails = mails

    def my_addresses(self):
        return {"me@example.com"}

    def list_between(self, start, end, limit):
        return [{key: row[key] for key in ("id", "from", "to", "cc", "date", "subject")}
                for row in self.mails if start <= row["date"] < end]

    def get_email_body(self, message_id):
        return next(row["body"] for row in self.mails if row["id"] == message_id)


def mail(n, address, body, *, name=""):
    return {"id": f"m{n}", "from": f"{name} <{address}>", "to": ["me@example.com"], "cc": [], "subject": "plans",
            "date": (NOW - timedelta(hours=2) + timedelta(minutes=n)).isoformat(), "body": body}


def cite(n):
    return "gmail:" + item_results.mail_store.short_id(f"m{n}")


@pytest.fixture
def batch(root, monkeypatch):
    def run(mails, progress=None):
        monkeypatch.setattr(service, "mail_client", lambda kind: Mailbox(mails))
        source = {"gmail": {"kind": "gmail", "enabled": True, "consented": True, "exclude_automated": True,
                            "since": (NOW - timedelta(days=1)).isoformat()}}
        return service.prepare_sync(root, source, progress or {}, read_config(root))
    return run


def test_mail_for_a_page_that_rested_today_is_not_lost(root, batch):
    """It used to be marked read with no page turn: the page had changed nothing in the last day."""
    from connectonion.rem.leads import remember_no_change
    page(root, "people/ada.md", "Ada Lane", emails="ada@example.org")
    remember_no_change(root, "people/ada.md", True)
    mails = [mail(1, "ada@example.org", "Ada Lane here: the date moved to the 14th.")]
    assert batch(mails)["done"]
    assert result(root, cite(1))[:2] == ("waiting", ["people/ada.md"])
    rested(root)
    again = batch([], {"gmail": {"scanned_until": NOW.isoformat()}})
    assert again["leads"] == ["people/ada.md"] and ids(again["items"]) == [cite(1)]


def test_mail_for_a_sixth_page_waits_for_its_turn(root, batch):
    names = ["Ada Lane", "Bea Holt", "Cam Reed", "Dee Moss", "Eli Ford", "Fay Nash", "Gus Park"]
    mails = []
    for n, name in enumerate(names):
        address = name.split()[0].lower() + "@example.org"
        page(root, f"people/{name.split()[0].lower()}.md", name, emails=address)
        mails.append(mail(n, address, f"{name} here with news {n}."))
    first = batch(mails)
    assert len(first["leads"]) == 5 and len(first["arrived"]) == 7
    for record in first["leads"]:
        name = record.removeprefix("people/").removesuffix(".md").title()
        n = next(n for n, full in enumerate(names) if full.startswith(name))
        page(root, record, names[n], emails=f"{name.lower()}@example.org", cites=[cite(n)])
    counts = item_results.settle(root, "gmail", first["arrived"], pages=first["leads"])
    assert counts == {"written": 5, "waiting": 2}
    rested(root)
    again = batch([], {"gmail": {"scanned_until": NOW.isoformat()}})
    assert len(again["leads"]) == 2 and not set(again["leads"]) & set(first["leads"])


def test_mail_finds_its_page_by_address_when_the_name_is_not_in_it(root, batch):
    page(root, "people/ada.md", "Ada Lane", emails="ada@example.org")
    first = batch([mail(1, "ada@example.org", "The invoice is attached.")])
    assert first["leads"] == [], "no name to go by"
    item_results.settle(root, "gmail", first["arrived"])
    rested(root)
    assert batch([], {"gmail": {"scanned_until": NOW.isoformat()}})["leads"] == ["people/ada.md"]


def test_mail_about_a_project_with_folders_reaches_its_page(root, batch):
    """The project writer reads coding sessions only, so a mail left to it was read by nobody."""
    Notebook(root).write("projects/harbour.md", "# Harbour\n\n## Paths\n- /work/harbour\n\n## Sources\n")
    page(root, "people/ada.md", "Ada Lane", emails="ada@example.org")
    first = batch([mail(1, "ada@example.org", "The harbour job is approved.")])
    item_results.settle(root, "gmail", first["arrived"],
                        said=[{"sources": [cite(1)], "page": "projects/harbour.md", "reason": "approved"}])
    rested(root)
    assert batch([], {"gmail": {"scanned_until": NOW.isoformat()}})["leads"][0] == "projects/harbour.md"


def test_an_automatic_sender_is_listed_as_such(root, batch):
    batch([mail(1, "no-reply@shop.example", "Sale!")])
    assert result(root, cite(1))[:3] == ("not_needed", [], "An automatic sender")


def test_a_whole_sync_settles_its_batch_and_asks_the_last_page(root, monkeypatch):
    """The runner is the model's stand-in: it uses one mail, explains one and says nothing about the third."""
    page(root, "people/ada.md", "Ada Lane", emails="ada@example.org")
    mails = [mail(n, "ada@example.org", f"Ada Lane, note {n}.") for n in (1, 2, 3)]
    monkeypatch.setattr(service, "mail_client", lambda kind: Mailbox(mails))
    asked = []

    def turn(notebook, items, config, *, kind="", **options):
        asked.append(items[0]["unanswered"])
        text = notebook.read("people/ada.md")
        notebook.write("people/ada.md", text + f"- [1] {cite(1)}\n")
        return {"usage": None, "changed": ["people/ada.md"], "refused": 0,
                "item_answers": [{"sources": [cite(2)], "page": "", "reason": "thanks only"}]}

    monkeypatch.setattr("connectonion.rem.runner.run_stage", turn)
    source = {"gmail": {"kind": "gmail", "enabled": True, "consented": True,
                        "since": (NOW - timedelta(days=1)).isoformat()}}
    monkeypatch.setattr("connectonion.rem.quota.read", lambda config: None)
    record = service._sync_locked(root, source, {}, read_config(root), None)
    assert asked == [[cite(1), cite(2), cite(3)]]
    assert record["item_results"] == {"written": 1, "not_needed": 1, "waiting": 1}


def test_a_nightly_batch_asks_its_last_turn_and_settles_before_its_position_is_saved(root, tmp_path, batch, monkeypatch):
    page(root, "people/ada.md", "Ada Lane", emails="ada@example.org")
    task = batch([mail(n, "ada@example.org", f"Ada Lane, note {n}.") for n in (1, 2)])
    write_json(state_path(root, "progress.json"), {})
    cursor = {"batch": {**task, "progress_before": {}}, "batch_index": 0, "phase": "daily-update", "run": {"id": "run_1"}}
    directory = tmp_path / "task"
    directory.mkdir()
    prepared = native_round.prepare_batch(root, cursor, read_config(root), directory)
    assert "items.json" in prepared["task"]["prompt"] and cite(2) in prepared["task"]["prompt"]
    page(root, "people/ada.md", "Ada Lane", emails="ada@example.org", cites=[cite(1)])
    write_json(directory / "items.json", [{"sources": [cite(2)], "page": "", "reason": "thanks only"}])
    native_round._advance_batch(root, cursor, {"handler": "runner", "directory": str(directory), "record": "people/ada.md"},
                                {"changed": ["people/ada.md"]})
    assert native_round._finish_batch(root, cursor)
    assert result(root, cite(1))[0] == "written" and result(root, cite(2))[2] == "thanks only"
    assert cursor["batch"]["record"]["item_results"] == {"written": 1, "not_needed": 1}
    assert "arrived" not in cursor["batch"]
