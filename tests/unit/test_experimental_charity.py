"""`co charity` (#4396), offline: an invented register in the layout that data.gov.au documents."""

import csv
import io
import json
import time
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, charity
from connectonion.cli.main import app

runner = CliRunner()
COLUMNS = ["ABN", "Charity_Legal_Name", "Other_Organisation_Names", "Town_City", "State", "Postcode", "Charity_Website",
           "Registration_Date", "Date_Organisation_Established", "Charity_Size",
           *(f"Operates_in_{state}" for state in charity.STATES), "Operating_Countries", "PBI", "HPC",
           "Preventing_or_relieving_suffering_of_animals", "Advancing_natual_environment", "Aboriginal_or_TSI", "animals"]
ANIMALS = {"Preventing_or_relieving_suffering_of_animals": "Y", "animals": "Y"}
ROWS = [
    {"ABN": "99999999060", "Charity_Legal_Name": "The Blue Heron Shelter Ltd", "Other_Organisation_Names": "Heron House, Night Beds",
     "Town_City": "BEGA", "State": "NSW", "Postcode": "2550", "Charity_Website": "heron.example",
     "Registration_Date": "05/07/2019", "Date_Organisation_Established": "03/12/2001", "Charity_Size": "Small",
     "Operates_in_NSW": "Y", "Operates_in_ACT": "Y", "PBI": "Y"},
    {"ABN": "11000000948", "Charity_Legal_Name": "Royal League for the Care of Old Donkeys, New South Wales",
     "Town_City": "Bega", "State": "NSW", "Postcode": "2550", "Registration_Date": "03/12/2012", "Operates_in_NSW": "Y", **ANIMALS},
    {"ABN": "12000000000", "Charity_Legal_Name": "Aviary Friends Inc", "Town_City": "Perth", "State": "WA",
     "Postcode": "6000", "Registration_Date": "", "Operates_in_WA": "Y", **ANIMALS},
]


def as_csv(rows, columns=COLUMNS):
    out = io.StringIO()
    writer = csv.DictWriter(out, columns, restval="")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue().encode("utf-8-sig")


@pytest.fixture
def register(monkeypatch, tmp_path):
    """data.gov.au, with an answer a test can replace. register.calls counts the downloads."""
    register = SimpleNamespace(calls=0, answer=as_csv(ROWS), file=tmp_path / "charity" / "acnc-register.json")

    def get(url, **kwargs):
        register.calls += 1
        if isinstance(register.answer, Exception):
            raise register.answer
        return httpx.Response(200, content=register.answer, request=httpx.Request("GET", url),
                              headers={"last-modified": "Mon, 21 Dec 2026 01:00:00 GMT"})

    monkeypatch.setattr(httpx, "get", get)
    monkeypatch.setattr(environment, "global_config_dir", lambda: tmp_path)
    return register


def ask(*args):
    result = runner.invoke(app, ["charity", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["charity", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


@pytest.mark.parametrize("name", ["the blue heron shelter", "BlueHeron Shelter", "Night Beds"])
def test_a_registered_name_is_found_whatever_its_capitals_spaces_or_trading_name(register, name):
    answer = ask("check", name)
    [found] = answer["on_the_register"]
    assert (found["name"], found["registered_since"]) == ("The Blue Heron Shelter Ltd", "2019-07-05")
    assert found["purposes"] == ["public benevolent institution"] and found["works_in"] == ["ACT", "NSW"]
    assert found["official_page"].endswith("search=99999999060")
    assert "does not mean well run" in answer["note"] and "compare the ABN" in answer["note"]


@pytest.mark.parametrize("name,why", [
    ("Blue Herron Shelter", "spelled nearly like this"), ("heron shelter", "has all these words"),
    ("RLCOD NSW", "has these initials"), ("R.L.C.O.D.", "has these initials"),
])
def test_a_name_that_is_nearly_right_is_similar_and_never_said_to_be_registered(register, name, why):
    answer = ask("check", name)
    assert answer["on_the_register"] == []
    assert [one["why"] for one in answer["similar"]] == [why]


def test_an_invented_name_is_not_called_fake(register):
    answer = ask("check", "Zubizarreta Lantern Appeal")
    assert answer["on_the_register"] == answer["similar"] == []
    assert "does not make it fake" in answer["note"] and "revoked" in answer["note"]


def test_similar_names_that_are_not_shown_are_counted(register):
    register.answer = as_csv([{"ABN": str(number), "Charity_Legal_Name": f"Lantern Fund {number}"} for number in range(4)])
    answer = ask("check", "Lantern Fund", "-n", "1")
    assert len(answer["similar"]) == 1 and answer["more_similar"] == 3


def test_a_name_with_no_word_in_it_is_refused_before_the_download(register):
    assert "Give the name" in failure("check", "The Ltd")
    assert register.calls == 0


def test_show_takes_the_number_with_spaces_and_sends_people_elsewhere_for_tax(register):
    answer = ask("show", "99 999 999 060")
    assert answer["charity"]["established"] == "2001-12-03" and answer["charity"]["website"] == "heron.example"
    assert "abr.business.gov.au" in answer["tax_deductible_gifts"]


@pytest.mark.parametrize("number", ["99999999061", "9999999906", "abc"])
def test_a_mistyped_number_is_caught_before_the_download(register, number):
    assert "is not a valid ABN" in failure("show", number)
    assert register.calls == 0


def test_a_number_that_is_not_a_charity_points_to_the_business_register(register):
    said = failure("show", "99999999092")
    assert "is not in the copy" in said and "View?abn=99999999092" in said


def test_search_combines_place_and_purpose_and_counts_the_rest(register):
    assert [one["abn"] for one in ask("search", "--state", "nsw", "--purpose", "Animals")["charities"]] == ["11000000948"]
    answer = ask("search", "--town", "bega", "-n", "1")
    assert answer["charities"][0]["name"].startswith("Royal League") and answer["more"] == 1
    assert "says nothing about them" in answer["note"]
    assert ask("search", "--postcode", "6000")["charities"][0]["registered_since"] is None


def test_a_purpose_that_the_register_spells_wrong_is_still_found(register):
    assert ask("search", "--purpose", "natural environment")["purposes_searched"] == ["advancing natural environment"]


@pytest.mark.parametrize("args,said", [([], "Say where or what for"), (["--state", "Texas"], "is not one of ACT")])
def test_a_search_that_cannot_work_is_refused_before_the_download(register, args, said):
    assert said in failure("search", *args)
    assert register.calls == 0


def test_an_unknown_purpose_lists_the_known_ones(register):
    assert "health promotion charity" in failure("search", "--purpose", "zebras")


def test_the_register_is_downloaded_once_a_week_and_its_age_is_told(register):
    ask("check", "Heron House")
    assert ask("check", "Heron House")["register"]["published"] == "Mon, 21 Dec 2026 01:00:00 GMT"
    assert register.calls == 1
    make_older(register, days=8)
    assert ask("check", "Heron House")["register"]["age_days"] == 0
    assert register.calls == 2


def make_older(register, days):
    saved = json.loads(register.file.read_text(encoding="utf-8"))
    saved["downloaded"] = time.time() - days * 86400 - 60
    register.file.write_text(json.dumps(saved), encoding="utf-8")


def test_an_old_copy_is_used_and_said_to_be_old_when_the_site_is_down(register):
    ask("check", "Heron House")
    make_older(register, days=20)
    register.answer = httpx.ConnectError("no route")
    answer = ask("check", "Heron House")
    assert answer["on_the_register"] and answer["register"]["age_days"] == 20
    assert "older copy" in answer["register"]["note"]


def test_without_any_copy_a_site_that_is_down_is_an_error_and_no_answer(register):
    register.answer = httpx.ConnectError("no route")
    assert "ConnectError" in failure("check", "Heron House")


def test_a_page_in_place_of_the_register_is_not_saved(register):
    register.answer = b"<html>Down for maintenance</html>"
    assert "something other than the register" in failure("check", "Heron House")
    assert not register.file.exists()


def test_postcode_filters_locally_without_printing_the_postcode(register):
    rows = ask("search", "--postcode", "2550")["charities"]
    assert len(rows) == 2
    assert {row["address"].upper() for row in rows} == {"BEGA NSW"}
