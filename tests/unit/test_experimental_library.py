"""`co library` (#4394), offline: a pretend Koha that answers ILS-DI the way Koha 26.11 does, stale due date included."""

import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()


def due(days):
    return (datetime.now() + timedelta(days=days)).replace(hour=23, minute=59, second=0, microsecond=0)


@pytest.fixture
def koha(monkeypatch):
    """One member with three books. koha.calls holds the questions asked; koha.refuse the items it will not renew."""
    koha = SimpleNamespace(calls=[], refuse={"50": "on_reserve"}, broken=None, settings={
        "KOHA_URL": "https://library.example", "KOHA_CARD": "2352900044"},
        books={"60": ["The vixens.", due(20), 0, 0], "35": ["Programming the Perl DBI /", due(2), 0, 0],
               "50": ["Opus posthumous /", due(-3), 0, 1]})

    def loan(item):
        title, date, times, waiting = koha.books[item]
        return (f"<loan><itemnumber>{item}</itemnumber><title>{title}</title><author>A. Writer</author><date_due>{date}</date_due>"
                f"<renewals_count>{times}</renewals_count><holds_on_record>{waiting}</holds_on_record></loan>")

    def service(name, params):
        if name == "LookupPatron":
            return "<id>3</id>" if params["id"] == "2352900044" else "<message>PatronNotFound</message>"
        if name == "GetServices":
            return "" if params["item_id"] in koha.refuse else "<AvailableFor>loan renewal</AvailableFor>"
        if name == "RenewLoan":
            item, before = params["item_id"], koha.books[params["item_id"]][1]
            if item in koha.refuse:
                return f"<success>0</success><error>{koha.refuse[item]}</error><date_due>{before}</date_due>"
            koha.books[item][1] += timedelta(days=7)
            koha.books[item][2] += 1
            return f"<success>1</success><renewals>0</renewals><date_due>{before}</date_due>"
        holds = ("<hold><title>Kept book /</title><found>W</found><branchname>Midway</branchname><priority>0</priority>"
                 "<expirationdate>2027-01-05</expirationdate></hold><hold><title>Far book</title><branchname>Midway</branchname>"
                 "<priority>4</priority></hold>")
        return ("<firstname>Tanya</firstname><surname>Example</surname><dateofbirth>1966-10-14</dateofbirth>"
                f"<loans>{''.join(map(loan, koha.books))}</loans><holds>{holds}</holds>")

    def respond(method, url, params=None, **kwargs):
        koha.calls.append((url, params))
        if koha.broken and koha.broken[0] == params["service"]:
            if isinstance(koha.broken[1], Exception):
                raise koha.broken[1]
            return httpx.Response(200, text=koha.broken[1])
        name = params["service"]
        return httpx.Response(200, text=f'<?xml version="1.0" encoding="UTF-8" ?>\n<{name}>{service(name, params)}</{name}>')

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: koha.settings.get(name))
    return koha


def ask(*args):
    result = runner.invoke(app, ["library", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["library", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def renewals(koha):
    return [params["item_id"] for _, params in koha.calls if params["service"] == "RenewLoan"]


def test_list_puts_the_book_due_first_on_top_and_says_whose_card_it_is(koha):
    answer = ask("list")
    assert [loan["title"] for loan in answer["loans"]] == ["Opus posthumous", "Programming the Perl DBI", "The vixens."]
    assert answer["loans"][0]["days_left"] == -3 and answer["loans"][0]["people_waiting"] == 1
    assert answer["card_holder"] == "Tanya E."
    assert koha.calls[0][0] == "https://library.example/cgi-bin/koha/ilsdi.pl"


def test_other_details_koha_sends_about_the_member_are_not_printed(koha):
    assert "1966" not in json.dumps(ask("list")) and "Example" not in json.dumps(ask("holds"))


def test_due_within_keeps_overdue_books_and_counts_the_rest(koha):
    answer = ask("list", "--due-within", "2")
    assert [loan["item"] for loan in answer["loans"]] == ["50", "35"] and answer["not_shown"] == 1


def test_a_kept_book_is_ready_and_another_has_a_place_in_line(koha):
    ready, waiting = ask("holds")["holds"]
    assert (ready["title"], ready["ready"], ready["collect_before"], ready["place_in_line"]) == ("Kept book", True, "2027-01-05", None)
    assert (waiting["ready"], waiting["place_in_line"]) == (False, 4)


def test_the_preview_says_what_the_library_would_allow_and_renews_nothing(koha):
    answer = ask("renew", "--due-within", "2")
    assert {loan["item"]: loan["library_allows"] for loan in answer["body"]} == {"50": False, "35": True}
    assert "cannot be taken back" in answer["note"] and answer["target"] == {"card_holder": "Tanya E."}
    assert renewals(koha) == []


def test_the_new_due_date_comes_from_the_list_and_not_from_the_old_date_in_the_answer(koha):
    before = koha.books["35"][1]
    [renewed] = ask("renew", "35", "--yes")["renewed"]
    assert renewed["was_due"] == before.strftime("%Y-%m-%d %H:%M")
    assert renewed["due"] == (before + timedelta(days=7)).strftime("%Y-%m-%d %H:%M")


@pytest.mark.parametrize("code,why", [("on_reserve", "someone else is waiting for it"), ("a_new_code", "a_new_code")])
def test_a_refused_book_says_why_and_the_others_are_still_renewed(koha, code, why):
    koha.refuse["50"] = code
    answer = ask("renew", "--due-within", "2", "--yes")
    assert [(book["title"], book["why"]) for book in answer["refused"]] == [("Opus posthumous", why)]
    assert [book["title"] for book in answer["renewed"]] == ["Programming the Perl DBI"]


@pytest.mark.parametrize("args", [[], ["35", "--due-within", "3"]])
def test_which_books_must_be_said_in_one_way_before_anything_is_asked(koha, args):
    assert "Say which books" in failure("renew", *args)
    assert koha.calls == []


def test_a_book_you_did_not_borrow_stops_the_whole_command(koha):
    assert "not borrowed item 999" in failure("renew", "35", "999", "--yes")
    assert renewals(koha) == []


def test_nothing_due_is_no_error(koha):
    koha.books = {"60": koha.books["60"]}
    assert "Nothing is due within 3 days" in ask("renew", "--due-within", "3", "--yes")["note"]


def test_a_library_that_does_not_allow_this_computer_says_what_to_ask_for(koha):
    koha.broken = ("LookupPatron", "<ilsdi><code>NotAllowed</code><message>Unauthorized IP address: 10.0.0.1.</message></ilsdi>")
    said = failure("list")
    assert "Unauthorized IP address: 10.0.0.1." in said and "ILS-DI:AuthorizedIPs" in said


def test_an_unknown_card_names_the_setting(koha):
    koha.settings["KOHA_CARD"] = "1"
    assert "KOHA_CARD" in failure("list")


def test_a_page_that_is_no_koha_names_the_address_setting(koha):
    koha.broken = ("LookupPatron", "<!DOCTYPE html><p>Welcome<br>")
    assert "KOHA_URL answered, but not as a Koha library" in failure("list")


def test_a_library_that_goes_silent_during_a_renewal_sends_the_agent_to_the_list(koha):
    koha.broken = ("RenewLoan", httpx.ReadTimeout("slow"))
    said = failure("renew", "35", "--yes")
    assert "ReadTimeout" in said and "co library list" in said and "went through" in said


def test_a_card_number_never_crosses_the_internet_without_encryption(koha):
    koha.settings["KOHA_URL"] = "http://library.example.com"
    assert "https://" in failure("list") and koha.calls == []
