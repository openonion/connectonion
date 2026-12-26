"""The census: what the sources already list, handed over as signals."""

import ssl
from datetime import datetime

import pytest

from connectonion.rem.scan import _display_name, scan_people


class _September(datetime):
    """The fixtures are mail from September 2026; on 2026-10-11 a 30-day window no
    longer reached them, so every scan here found no one. The clock is fixed instead."""
    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 9, 15, tzinfo=tz)


@pytest.fixture(autouse=True)
def _mid_september(monkeypatch):
    monkeypatch.setattr("connectonion.rem.scan.datetime", _September)


class Box:
    def __init__(self, me, rows):
        self.me, self.rows = me, rows

    def my_addresses(self):
        return {self.me}

    def list_between(self, start, end, n):
        return [r for r in self.rows if start[:10] <= r["date"][:10] < end[:10]]


def test_the_other_partys_name_comes_from_their_side_of_the_mail():
    """Mail the user sent lists the user in From; a census read the user's own
    display name as Corin's, Briar's and a private Gmail's."""
    sent = {"from": "openonion ai <me@x.y>", "to": ["Corin Marsh <corin@g.com>"], "cc": []}
    assert _display_name(sent, "corin@g.com") == "Corin Marsh"
    received = {"from": "Corin Marsh <corin@g.com>", "to": ["me@x.y"], "cc": []}
    assert _display_name(received, "corin@g.com") == "Corin Marsh"


def test_own_addresses_are_never_correspondents_even_across_mailboxes():
    rows = [{"id": "1", "from": "me@x.y", "to": ["private@gmail.com"], "cc": [], "date": "2026-09-10", "subject": "s"},
            {"id": "2", "from": "Corin <corin@g.com>", "to": ["me@x.y"], "cc": [], "date": "2026-09-11", "subject": "s"}]
    people = scan_people({"outlook": Box("me@x.y", rows)}, days=30, own_addresses={"private@gmail.com"})
    assert [p["address"] for p in people] == ["corin@g.com"]


def test_one_sent_mail_maps_every_recipient_without_duplicate_person_counts():
    rows = [{"id": "shared", "from": "me@x.y", "to": ["a@g.com", "b@g.com"],
             "cc": ["b@g.com"], "date": "2026-09-10", "subject": "plan"}]
    people = scan_people({"outlook": Box("me@x.y", rows)}, days=30, own_addresses=set())
    assert {p["address"]: p["mails"] for p in people} == {"a@g.com": 1, "b@g.com": 1}


@pytest.mark.parametrize("reply_first", [False, True])
def test_a_named_corecipient_can_identify_an_existing_outgoing_contact(reply_first):
    sent = [{"id": str(n), "from": "me@x.y", "to": ["a@school.example"], "cc": [],
             "date": "2026-09-10", "subject": "project"} for n in (1, 2)]
    reply = {"id": "reply", "from": "Mentor <mentor@school.example>",
             "to": ["me@x.y", "Alex Chen <a@school.example>"],
             "cc": ["Unrelated Guest <guest@school.example>"], "date": "2026-09-11", "subject": "Re: project"}
    rows = [reply, *sent] if reply_first else [*sent, reply]
    people = {p["address"]: p for p in scan_people({"outlook": Box("me@x.y", rows)}, 30, set())}
    assert people["a@school.example"]["name"] == "Alex Chen"
    assert (people["a@school.example"]["mails"], people["a@school.example"]["sent"],
            people["a@school.example"]["received"]) == (2, 2, 0)
    assert "guest@school.example" not in people
    assert "me@x.y" not in people


def test_all_history_finds_old_people_and_splits_full_provider_listings():
    class Capped(Box):
        def list_between(self, start, end, n):
            return super().list_between(start, end, n)[:n]

    rows = [{"id": "old", "from": "Old Friend <old@example.org>", "to": ["me@x.y"],
             "cc": [], "date": "1998-06-01T00:00:00+00:00", "subject": "hello"}]
    rows += [{"id": f"recent-{n}", "from": "New Friend <new@example.org>", "to": ["me@x.y"],
              "cc": [], "date": f"2025-02-{1 + n % 25:02d}T00:00:00+00:00", "subject": "hello"}
             for n in range(211)]
    observed, windows = [], []
    people = scan_people({"gmail": Capped("me@x.y", rows)}, 90, set(),
                         on_row=lambda provider, row: observed.append(row["id"]),
                         on_window=lambda *args: windows.append(args), all_history=True)
    assert {row["address"]: row["mails"] for row in people} == {
        "old@example.org": 1, "new@example.org": 211}
    assert len(observed) == len(set(observed)) == 212
    assert any(window[1].startswith("1998") for window in windows)


@pytest.mark.parametrize("failure", [ssl.SSLError, ConnectionError])
def test_all_history_reads_the_newest_years_first_and_keeps_them_when_the_connection_fails(failure, monkeypatch):
    from connectonion.rem.map import _mail_rows

    slept, failed_windows = [], []
    monkeypatch.setattr("connectonion.rem.mail.time.sleep", slept.append)

    class Interrupted(Box):
        def list_between(self, start, end, n):
            if start[:4] < "2010":
                failed_windows.append((start, end, n))
                raise failure("connection lost")
            return super().list_between(start, end, n)

    old = {"id": "old", "from": "Old Friend <old@example.org>", "to": ["me@x.y"],
           "cc": [], "date": "2020-06-01T00:00:00+00:00", "subject": "hello"}
    other = {"id": "other", "from": "Other Friend <other@example.org>", "to": ["me2@x.y"],
             "cc": [], "date": "2020-07-01T00:00:00+00:00", "subject": "hello"}
    class Inventory:
        def __init__(self): self.windows = []
        def mail(self, *args): pass
        def window(self, *args): self.windows.append(args)

    errors, coverage = [], []
    inventory = Inventory()
    people, _ = _mail_rows({"outlook": Interrupted("me@x.y", [old]),
                            "gmail": Box("me2@x.y", [other])}, 36500, set(),
                           coverage, errors, inventory=inventory, all_history=True)
    assert {person["address"]: person["mails"] for person in people} == {
        "old@example.org": 1, "other@example.org": 1}
    assert slept == [2, 4, 8]  # No sleep after the fourth and final failure.
    assert len(failed_windows) == 4 and len(set(failed_windows)) == 1
    assert len(errors) == 1 and errors[0]["stage"] == "metadata-window"
    assert errors[0]["start"].startswith("1970") and "2009" < errors[0]["end"][:4] < "2012"
    assert any("outlook" in note and "incomplete" in note for note in coverage)
    assert any(row[0] == "outlook" and row[-1] is False for row in inventory.windows)


def test_signals_are_handed_over_and_verdicts_are_not():
    rows = [{"id": "1", "from": "no-reply.products@edm.bank.au", "to": ["me@x.y"], "cc": [], "date": "2026-09-10", "subject": "Statement"},
            {"id": "2", "from": "no-reply.products@edm.bank.au", "to": ["me@x.y"], "cc": [], "date": "2026-09-11", "subject": "Statement"},
            {"id": "3", "from": "Corin <corin@g.com>", "to": ["me@x.y"], "cc": [], "date": "2026-09-11", "subject": "Re: terms"},
            {"id": "4", "from": "me@x.y", "to": ["corin@g.com"], "cc": [], "date": "2026-09-12", "subject": "terms"}]
    people = {p["address"]: p for p in scan_people({"outlook": Box("me@x.y", rows)}, days=30, own_addresses=set())}
    bank, corin = people["no-reply.products@edm.bank.au"], people["corin@g.com"]
    # the pattern anchored at "@" missed this one; anywhere before the @ catches it
    assert bank["automated_hint"] and bank["one_way"]
    assert not corin["automated_hint"] and not corin["one_way"]
    assert corin["sent"] == 1 and corin["received"] == 1
    assert "terms" in corin["subjects"][0]
    # nothing is dropped here: classifying is the Skill's job
    assert len(people) == 2


def test_one_transient_timeout_does_not_end_the_gather(monkeypatch):
    """The owner's first investigation died on one slow body fetch."""
    from connectonion.rem import investigate as inv

    monkeypatch.setattr(inv.time if hasattr(inv, "time") else __import__("time"), "sleep", lambda s: None)
    calls = {"n": 0}

    class Flaky:
        def my_addresses(self): return {"me@x.y"}
        def list_between(self, s, e, n):
            return [{"id": "1", "from": "Corin <corin@g.com>", "to": ["me@x.y"], "cc": [],
                     "date": "2026-09-10T00:00:00+00:00", "subject": "terms"}]
        def get_email_body(self, i):
            calls["n"] += 1
            if calls["n"] == 1:
                raise TimeoutError("The read operation timed out")
            return "--- Email Body ---\nhello"

    items, coverage = inv.gather("Corin", ["corin"], days=7, clients={"outlook": Flaky()}, subscriptions={})
    assert len(items) == 1 and calls["n"] == 2
    assert "1 matched" in coverage[0]


def test_a_persistent_failure_still_surfaces(monkeypatch):
    from connectonion.rem import investigate as inv
    import time
    monkeypatch.setattr(time, "sleep", lambda s: None)

    class Down:
        def my_addresses(self): return {"me@x.y"}
        def list_between(self, s, e, n): raise TimeoutError("timed out")
        def get_email_body(self, i): return ""

    import pytest
    with pytest.raises(TimeoutError):
        inv.gather("x", ["x"], days=7, clients={"outlook": Down()}, subscriptions={})


def test_a_senders_name_is_read_from_from_name_when_from_is_a_bare_address():
    """Outlook and Gmail hand back `from` bare and the name beside it; a real
    census left Greta, Rowan and Dewi nameless for exactly this reason."""
    row = {"from": "greta.holloway@unsw.edu.au", "from_name": "Greta Holloway", "to": ["me@x.y"], "cc": []}
    assert _display_name(row, "greta.holloway@unsw.edu.au") == "Greta Holloway"


def test_material_over_the_room_is_digested_in_order_not_dropped():
    """Corin's investigation kept the newest 107 of 182 and dropped 75 -- the
    oldest, where the terms of the relationship were set."""
    from connectonion.rem.investigate import digest_in_chunks
    config = {"limits": {"extract_items_per_batch": 3, "extract_chars_per_batch": 10_000}}
    items = [{"text": f"m{d}", "source": f"outlook:{d}", "timestamp": f"2026-09-{d:02d}T00:00:00+00:00", "project": ""}
             for d in range(1, 8)]
    seen = []

    def extractor(chunk, cfg, kind):
        seen.append(([i["text"] for i in chunk], kind))
        return {"notes": "## People\n- " + ",".join(i["text"] for i in chunk), "usage": {"input_tokens": 10}}

    digests, usage = digest_in_chunks(items, config, extractor)
    assert [c for c, _ in seen] == [["m1", "m2", "m3"], ["m4", "m5", "m6"], ["m7"]]   # oldest first, nothing lost
    assert all(kind == "outlook" for _, kind in seen)                              # single-source chunk names its kind
    assert len(digests) == 3 and all(d["role"] == "extract" for d in digests)
    assert usage == {"input_tokens": 30}


def test_a_chunk_with_nothing_worth_keeping_yields_no_digest():
    from connectonion.rem.investigate import digest_in_chunks
    from connectonion.rem.extract import NOTHING
    config = {"limits": {"extract_items_per_batch": 40, "extract_chars_per_batch": 10_000}}
    items = [{"text": "noise", "source": "gmail:1", "timestamp": "2026-09-01T00:00:00+00:00", "project": ""}]
    digests, _ = digest_in_chunks(items, config, lambda c, cfg, k: {"notes": NOTHING, "usage": None})
    assert digests == []


def test_the_runner_is_a_choice_between_the_two_harnesses(tmp_path, monkeypatch):
    from connectonion.rem.config import prepare, read_config, set_config
    from connectonion.rem.files import RemError
    monkeypatch.setattr("connectonion.rem.runner.ready", lambda config: ("", ""))
    root = tmp_path / "rem"; prepare(root)
    assert read_config(root)["runner"] == "codex"
    set_config(root, ["runner", "coai"])
    assert read_config(root)["runner"] == "coai"
    with pytest.raises(RemError) as caught:
        set_config(root, ["runner", "ollama"])
    assert "codex" in str(caught.value) and "coai" in str(caught.value)


def test_under_coai_the_page_is_read_back_from_disk(tmp_path, monkeypatch):
    """The Skill writes the page itself; what changed is what is on disk, and
    the status line names the sources this code searched."""
    from connectonion.rem.config import prepare, set_config
    from connectonion.rem import investigate as inv
    root = tmp_path / "rem"; prepare(root); set_config(root, ["runner", "coai"])
    nb = inv.Notebook(root)
    nb.stub_person("people/rowan.md", "Rowan Ashdown", ["rowan"], email="rowan.ashdown@unsw.edu.au")

    class Quiet:
        def my_addresses(self): return {"me@x.y"}
        def list_between(self, s, e, n):
            return [{"id": "q1", "from": "rowan.ashdown@unsw.edu.au", "to": ["me@x.y"], "subject": "Hi", "date": s}]
        def get_email_body(self, i): return "Hi, Rowan here."

    handed = []

    def fake_co_ai(argv, cwd, capture_output, text, timeout, env=None, **kwargs):
        import types
        if argv[1] == "-c":  # the Skill check before the gather (#1974)
            return types.SimpleNamespace(stdout="", stderr="", returncode=0)
        page = root / "people/rowan.md"
        import re
        from pathlib import Path
        # Read while the turn runs: a finished task keeps no copy of it (#1958).
        handed.extend(__import__("json").loads(next(Path(cwd).glob("investigate-*/material.json")).read_text()))
        candidate = Path(re.search(r'page is the file (.+?candidate.md)', argv[-1])[1])
        web = candidate.parent / 'web'
        web.mkdir()
        (web / 'contact.md').write_text('Rowan’s phone: +61 2 9385 1000')
        (web / 'sources.json').write_text(__import__('json').dumps([{
            'url': 'https://example.org/contact', 'file': 'contact.md', 'date': '2026-09-19'}]))
        candidate.write_text(page.read_text().replace("- Phone: Unknown", "- Phone: +61 2 9385 1000 [W1]").replace(
            '- (none yet)', '- [W1] https://example.org/contact — observed 2026-09-19')
            .replace('- Unknown — not investigated yet', '- Unknown'))
        import json, types
        return types.SimpleNamespace(stdout=json.dumps({"outcome": "natural", "result": "filled", "usage": {"cost": 0.01}}),
                                     stderr="", returncode=0)

    monkeypatch.setattr(inv.subprocess if hasattr(inv, "subprocess") else __import__("subprocess"), "run", fake_co_ai)
    monkeypatch.setattr("shutil.which", lambda name: "/usr/local/bin/co")
    out = inv.investigate(root, "people/rowan.md", "Rowan Ashdown", ["rowan"], days=7,
                          clients={"outlook": Quiet()}, subscriptions={})
    assert out["changed"] == ["people/rowan.md"]
    status = [l for l in nb.read("people/rowan.md").splitlines() if l.startswith("Investigation:")][0]
    assert "outlook" in status
    assert handed[0]["role"] == "page"


def test_an_organisation_is_only_proposed_where_two_people_share_a_work_domain():
    """Measured over 180 real days: 182 correspondents, 168 of them on a work domain,
    but 111 of those domains hold exactly one person. A page for each would repeat the
    one-line-person failure at company scale. What earns a page is a domain several
    people write from -- unsw.edu.au alone holds 24 -- because then the same
    institutional facts are otherwise copied onto every one of their pages."""
    from connectonion.rem.scan import scan_orgs
    people = [
        {"address": "rowan.ashdown@unsw.edu.au", "name": "Rowan Ashdown", "mails": 7, "last": "2026-09-10"},
        {"address": "i.falk@unsw.edu.au", "name": "Ingrid Falk", "mails": 6, "last": "2026-09-12"},
        {"address": "greta@unsw.edu.au", "name": "Greta Holloway", "mails": 15, "last": "2026-09-01"},
        {"address": "solo@dataquaranteed.com", "name": "Siraj Deen", "mails": 4, "last": "2026-09-09"},
        {"address": "corin@gmail.com", "name": "Corin", "mails": 30, "last": "2026-09-14"},
        {"address": "someone.else@gmail.com", "name": "Else", "mails": 9, "last": "2026-09-14"},
    ]
    orgs = scan_orgs(people)
    assert [o["domain"] for o in orgs] == ["unsw.edu.au"]          # the only domain two people share
    assert orgs[0]["people"] == 3 and orgs[0]["mails"] == 28
    assert orgs[0]["addresses"][0] == "greta@unsw.edu.au"          # busiest first
    assert "Rowan Ashdown" in orgs[0]["names"]
    assert orgs[0]["last"] == "2026-09-12"


def test_a_personal_mailbox_is_never_an_organisation():
    """gmail.com is not a company however many people write from it."""
    from connectonion.rem.scan import scan_orgs
    people = [{"address": f"p{i}@gmail.com", "name": f"P{i}", "mails": 5, "last": "2026-09-10"} for i in range(4)]
    people += [{"address": "a@hotmail.com", "name": "A", "mails": 5, "last": "2026-09-10"},
               {"address": "b@hotmail.com", "name": "B", "mails": 5, "last": "2026-09-10"}]
    assert scan_orgs(people) == []


def test_a_short_provider_address_or_a_home_internet_mailbox_is_not_an_organisation():
    """1.9.2b1 wrote orgs/pm-me (Proton's short addresses) and orgs/xtra-co-nz (Spark NZ home mail)."""
    from connectonion.rem.scan import personal_mailbox
    assert all(map(personal_mailbox, ["pm.me", "xtra.co.nz", "tpg.com.au", "iinet.net.au", "comcast.net"]))
    assert not personal_mailbox("unsw.edu.au")


def test_a_single_person_on_a_work_domain_stays_a_field_unless_asked_for():
    """One person with a work address is a `Company:` field on their own page. The
    threshold can be lowered deliberately, which is how a one-person client that
    signed a contract gets a page."""
    from connectonion.rem.scan import scan_orgs
    people = [{"address": "solo@dataquaranteed.com", "name": "Siraj", "mails": 4, "last": "2026-09-09"}]
    assert scan_orgs(people) == []
    assert [o["domain"] for o in scan_orgs(people, min_people=1)] == ["dataquaranteed.com"]


def test_a_domain_that_only_sends_notices_is_not_an_organisation_we_deal_with():
    """Run against 180 real days, the first version proposed 53 organisations and the
    top of the list was google.com (29 "people": Google Analytics, Google Play),
    mail.anthropic.com, an event platform's per-event senders, and the user's own
    agent domain. None is a relationship; all are one-way notices. What makes a
    domain an organisation is that people there write *to* the user and are written
    back to, so only those count toward the threshold -- the rest stay visible on the
    row, because a domain can hold both."""
    from connectonion.rem.scan import scan_orgs
    notices = [{"address": f"noreply+{i}@google.com", "name": "Google Play", "mails": 4, "last": "2026-09-10",
                "automated_hint": True, "one_way": True} for i in range(29)]
    real = [{"address": "rowan@unsw.edu.au", "name": "Rowan", "mails": 7, "last": "2026-09-10",
             "automated_hint": False, "one_way": False},
            {"address": "ingrid@unsw.edu.au", "name": "Ingrid", "mails": 6, "last": "2026-09-12",
             "automated_hint": False, "one_way": False},
            {"address": "no-reply@unsw.edu.au", "name": "UNSW Alerts", "mails": 40, "last": "2026-09-12",
             "automated_hint": True, "one_way": True}]
    orgs = scan_orgs(notices + real)
    assert [o["domain"] for o in orgs] == ["unsw.edu.au"]
    org = orgs[0]
    assert org["people"] == 2          # the two who correspond decide the threshold
    assert org["notices"] == 1         # the alert sender is still reported, not hidden
    assert org["addresses"][0] == "rowan@unsw.edu.au"   # ranked among the people, not the notices


def test_the_users_own_domain_is_not_an_organisation_they_deal_with():
    """In this census example, `example.com` has four correspondents: the
    user's own agent addresses. A domain the user sends from is the user."""
    from connectonion.rem.scan import scan_orgs
    rows = [{"address": f"agent{i}@example.com", "name": f"0x{i}", "mails": 3, "last": "2026-09-10",
             "automated_hint": False, "one_way": False} for i in range(4)]
    rows += [{"address": "rowan@unsw.edu.au", "name": "Rowan", "mails": 7, "last": "2026-09-10",
              "automated_hint": False, "one_way": False},
             {"address": "ingrid@unsw.edu.au", "name": "Ingrid", "mails": 6, "last": "2026-09-12",
              "automated_hint": False, "one_way": True}]
    orgs = scan_orgs(rows, own_addresses={"ellis@example.com", "me@x.y"})
    assert [o["domain"] for o in orgs] == ["unsw.edu.au"]


def test_the_row_carries_how_many_of_them_wrote_back():
    """Neither count decides it alone. Two-way correspondence is the strongest signal
    a domain is a counterparty, but a reply sent from the user's other mailbox leaves
    `sent` at zero, so a real client can look one-way. Both numbers go on the row and
    the Skill judges: brand names all one-way is a vendor, human names are people."""
    from connectonion.rem.scan import scan_orgs
    rows = [{"address": "tara@cubpbc.com", "name": "Tara Sassine", "mails": 3, "last": "2026-09-10",
             "automated_hint": False, "one_way": True},
            {"address": "gemma@cubpbc.com", "name": "Gemma Ingles", "mails": 2, "last": "2026-09-11",
             "automated_hint": False, "one_way": False}]
    org = scan_orgs(rows)[0]
    assert org["people"] == 2 and org["two_way"] == 1


# Names (#1844). On the owner's map 195 people were only an address, and 190 of
# them were people the owner had written to and never heard from: the To line
# the owner typed carried no name, so there was nothing to read. What was there
# was the owner's own greeting -- "Hi Fenwick,", "Fenwick 你好，", "子亚，" -- and,
# for a few, a saved contact.

def _sent(to, snippet, cc=()):
    return {"id": snippet[:6], "from": "me@x.y", "to": list(to), "cc": list(cc),
            "date": "2026-09-10", "subject": "s", "snippet": snippet}


def test_a_name_in_a_list_of_recipients_is_that_recipients_name():
    """Stripping every <...> out of a two-recipient header once handed both
    people the name 'Corin Marsh", "Briar'."""
    row = {"from": "me@x.y", "to": ['"Corin Marsh" <corin@g.com>, "Briar" <briar@g.com>'], "cc": []}
    assert _display_name(row, "briar@g.com") == "Briar"
    assert _display_name(row, "corin@g.com") == "Corin Marsh"
    assert _display_name({"from": "me@x.y", "to": ['"a@b.co" <a@b.co>'], "cc": []}, "a@b.co") == ""
    # A sender whose display name is an address has no name (a real map listed
    # "no-reply@anz.greenhouse.io" as a person's name).
    assert _display_name({"from": "n@g.io", "from_name": "no-reply@g.io", "to": ["me@x.y"]}, "n@g.io") == ""


@pytest.mark.parametrize("snippet,name", [
    ("Hi Fenwick, the new batch is ready", "Fenwick"),
    ("Fenwick 你好， 新一批悉尼租房线索已经整理完成", "Fenwick"),
    ("子亚， 附件是我们整理的第一批", "子亚"),
    ("Dear Brianna, Thanks for the call", "Brianna"),
    ("Hi Simon, Here&#39;s the attachment", "Simon"),
    ("Hi shen, You joined one of our meetups", "Shen"),
    ("Hi everyone, Thank you for Thursday", ""),
    ("您好， 请以本邮件中的版本为准", ""),
    ("Hi, Attached is the report", ""),
    ("check worker", ""),
    # 1.9.2b1: a one-word reply above the quote made a person called "On Fri".
    ("hi On Fri, May 8, 2026 at 5:06 PM openonion ai wrote:", ""),
    ("Hi On 2026-05-08, Corin wrote:", ""),
])
def test_the_owners_greeting_names_the_person_they_wrote_to(snippet, name):
    people = scan_people({"gmail": Box("me@x.y", [_sent(["p@q.com"], snippet)])}, days=30, own_addresses=set())
    assert people[0]["name"] == name


def test_a_greeting_to_several_people_names_none_of_them():
    rows = [_sent(["a@q.com", "b@q.com"], "Hi Fenwick, both of you"),
            _sent(["c@q.com"], "Hi Fenwick, you too", cc=["d@q.com"])]
    people = {p["address"]: p["name"] for p in scan_people({"gmail": Box("me@x.y", rows)}, 30, set())}
    # Every recipient is mapped (one mail to several people is about each of
    # them); the greeting still names none, since nobody can say which it meant.
    assert people == {"a@q.com": "", "b@q.com": "", "c@q.com": "", "d@q.com": ""}


def test_the_name_they_write_under_beats_the_owners_greeting():
    rows = [_sent(["corin@g.com"], "Hi Od, quick one"),
            {"id": "r", "from": "Corin Marsh <corin@g.com>", "to": ["me@x.y"], "cc": [], "date": "2026-09-11", "subject": "s"}]
    assert scan_people({"gmail": Box("me@x.y", rows)}, 30, set())[0]["name"] == "Corin Marsh"


class Contacts(Box):
    def contact_names(self):
        return {"fenwick@q.com": "Fenwick Kim", "corin@g.com": "Corin (saved)"}


def test_a_saved_contact_names_someone_the_mail_does_not():
    rows = [_sent(["fenwick@q.com"], "Hi Fenwick, the batch"),
            {"id": "r", "from": "Corin Marsh <corin@g.com>", "to": ["me@x.y"], "cc": [], "date": "2026-09-11", "subject": "s"}]
    people = {p["address"]: p["name"] for p in scan_people({"gmail": Contacts("me@x.y", rows)}, 30, set())}
    assert people == {"fenwick@q.com": "Fenwick Kim", "corin@g.com": "Corin Marsh"}


def test_contacts_that_cannot_be_read_leave_the_map_to_the_mail():
    class Broken(Box):
        def contact_names(self):
            raise PermissionError("no contacts scope")
    people = scan_people({"gmail": Broken("me@x.y", [_sent(["p@q.com"], "Hi Fenwick,")])}, 30, set())
    assert people[0]["name"] == "Fenwick"


def test_a_greeting_to_an_agents_address_does_not_name_the_agent_after_its_owner():
    """ "Hi Corin," to 0x3c3ae74550@mail.openonion.ai titled Corin's agent "Corin", a
    second page with the person's name."""
    people = scan_people({"gmail": Box("me@x.y", [_sent(["0x3c3ae74550@mail.openonion.ai"], "Hi Corin, confirmed")])},
                         30, set())
    assert people[0]["name"] == ""


def test_a_header_word_is_not_a_name():
    """A page titled "From gws": the owner's test mail put that text in the To line."""
    sent = {"from": "me@x.y", "to": ["From gws <ellis.work@example.com>"], "cc": []}
    assert _display_name(sent, "ellis.work@example.com") == ""
    assert _display_name({"from": "me@x.y", "to": ["Fromm Ada <a@b.c>"], "cc": []}, "a@b.c") == "Fromm Ada"
