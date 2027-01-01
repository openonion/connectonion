"""`co film` (#4368), offline: a Letterboxd export and Wikidata's answers, both invented."""

import json
import zipfile
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
HEAD = "Date,Name,Year,Letterboxd URI"
DIARY = HEAD + ",Rating,Rewatch,Tags,Watched Date"
EXPORT = {
    "watched.csv": f'{HEAD}\n2024-01-05,"Paper, Lanterns",1984,u\n2024-01-05,The Lighthouse Keeper,2009,u\n2024-01-05,Été,2016,u\n',
    "ratings.csv": f'{HEAD},Rating\n2024-01-05,"Paper, Lanterns",1984,u,5\n2024-01-05,Été,2016,u,2.5\n',
    "diary.csv": f'{DIARY}\n2025-03-02,"Paper, Lanterns",1984,u,5,Yes,,2025-03-01\n',
    "likes/films.csv": f"{HEAD}\n2024-01-05,The Lighthouse Keeper,2009,u\n",
    "watchlist.csv": f"{HEAD}\n2024-01-05,Night Ferry,2015,u\n",
    "deleted/diary.csv": f"{DIARY}\n2025-03-02,Taken Back,1979,u,1,,,2025-03-01\n",
}


def fact(number, title, years, minutes, wikipedias):
    """One film in the rows that Wikidata's query service sends: one row for each fact."""
    page = f"http://www.wikidata.org/entity/Q{number}"
    found = [("title", title), ("directors", "Ada Example"), ("genres", "drama film"), ("wikipedias", str(wikipedias)),
             *(("year", str(year)) for year in years), *(("seconds", str(one * 60)) for one in minutes)]
    return [{"film": {"value": page}, "what": {"value": what}, "value": {"value": value}} for what, value in found]


FILMS = [*fact(1, "Lighthouse Keeper", [2009], [97], 90), *fact(2, "Night Ferry", [2014, 2015], [108], 75),
         *fact(3, "Long Winter", [1982, 2007], [112, 131], 60), *fact(4, "No Length", [1990], [], 5)]


def answer(rows):
    return httpx.Response(200, json={"results": {"bindings": rows}})


@pytest.fixture
def wikidata(monkeypatch, tmp_path):
    """Wikidata's query service. wikidata.asked holds the queries; the first of a pair finds films, the second reads facts."""
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(tmp_path / "config"))
    ids = [{"film": {"value": f"http://www.wikidata.org/entity/Q{number}"}, "known": {"value": "9"}} for number in (1, 2, 3, 4)]
    wikidata = SimpleNamespace(asked=[], sent=[], ids=answer(ids), facts=answer(FILMS), folder=tmp_path)

    def respond(method, url, **kwargs):
        query = kwargs["params"]["query"]
        wikidata.asked.append(query)
        wikidata.sent.append(kwargs)
        found = wikidata.facts if query.startswith("SELECT ?film ?what") else wikidata.ids
        if isinstance(found, Exception):
            raise found
        return found

    monkeypatch.setattr(httpx, "request", respond)
    return wikidata


@pytest.fixture
def export(wikidata):
    path = wikidata.folder / "export.zip"
    with zipfile.ZipFile(path, "w") as archive:
        for name, text in EXPORT.items():
            archive.writestr(name, text)
    return str(path)


def film(*args):
    result = runner.invoke(app, ["film", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["film", *args]).exception
    assert isinstance(error, ExperimentError), error
    return str(error)


def titles(found):
    return [one["title"] for one in found["films"]]


def test_an_export_is_counted_and_what_was_deleted_on_letterboxd_stays_out(export):
    found = film("import", export)
    assert (found["seen"], found["rated"], found["hearts"], found["watchlist"]) == (3, 2, 1, 1)


def test_liked_is_a_high_rating_or_a_heart(export):
    film("import", export)
    assert titles(film("liked")) == ["Paper, Lanterns", "The Lighthouse Keeper"]
    assert titles(film("liked", "--min", "2")) == ["Paper, Lanterns", "Été", "The Lighthouse Keeper"]


def test_since_goes_by_the_evening_in_the_diary(export):
    film("import", export)
    assert film("liked", "--since", "2025")["films"] == [
        {"title": "Paper, Lanterns", "year": 1984, "rating": 5.0, "heart": False, "watched": "2025-03-01"}]


def test_a_seen_film_is_left_out_even_with_another_article(export):
    film("import", export)
    found = film("search", "drama")
    assert titles(found) == ["Night Ferry", "Long Winter", "No Length"]
    assert found["already_seen"] == 1


def test_a_film_from_the_watchlist_is_marked_though_its_year_differs_by_one(export):
    film("import", export)
    assert [one["on_your_watchlist"] for one in film("search", "drama")["films"]] == [True, False, False]


def test_every_cut_must_fit_and_an_unknown_length_does_not(wikidata):
    assert titles(film("search", "drama", "--under", "120")) == ["Lighthouse Keeper", "Night Ferry"]
    [long] = film("search", "drama", "--since", "1980", "--under", "140", "-n", "3")["films"][2:]
    assert (long["minutes"], long["other_cuts"], long["year"]) == (131, [112], 1982)


def test_a_showing_years_later_does_not_make_an_old_film_new(wikidata):
    assert "Long Winter" not in titles(film("search", "drama", "--since", "2000"))


def test_a_search_without_an_import_says_that_nothing_was_left_out(wikidata):
    assert "co film import" in film("search", "drama")["note"]


def test_words_reach_wikidata_as_quoted_text(wikidata):
    film("search", 'odd" } genre', "--by", "Ada \\ Example")
    assert '"odd\\" } genre"@en' in wikidata.asked[0]
    assert '"Ada \\\\ Example"@en' in wikidata.asked[0]


def test_wikidata_is_told_who_asks_and_nothing_about_the_user(export, wikidata):
    film("import", export)
    film("search", "drama")
    assert wikidata.sent[0]["headers"]["User-Agent"].startswith("connectonion/")
    assert "Lanterns" not in "".join(wikidata.asked)


def test_facts_say_whether_the_user_saw_it(export):
    film("import", export)
    [seen, *others] = film("facts", "Lighthouse Keeper")["films"]
    assert seen["you"] == {"seen": True, "rating": None, "watched": "2024-01-05"}
    assert others[1]["you"] is None


def test_a_title_wikidata_does_not_have(wikidata):
    wikidata.ids = answer([])
    assert 'exactly "night ferry"' in failure("facts", "night ferry")
    assert len(wikidata.asked) == 1


def test_a_film_noted_here_is_left_out_of_the_next_search(wikidata):
    film("watched", "Night Ferry", "--year", "2015")
    assert "Night Ferry" not in titles(film("search", "drama"))


def test_a_new_import_does_not_undo_a_rating_given_here(export):
    film("import", export)
    film("watched", "Lighthouse Keeper", "--rating", "3")
    assert film("import", export)["kept_from_co_film_watched"] == 1
    [kept] = [one for one in film("liked")["films"] if one["title"] == "The Lighthouse Keeper"]
    assert (kept["rating"], kept["heart"]) == (3.0, True)


@pytest.mark.parametrize("args", [["--rating", "4.2"], ["--on", "yesterday"]])
def test_a_rating_or_day_that_cannot_be_is_not_saved(wikidata, args):
    failure("watched", "Night Ferry", *args)
    assert "No films are saved" in failure("liked")


def test_what_is_not_an_export_is_refused(wikidata):
    text, other = wikidata.folder / "notes.zip", wikidata.folder / "other.zip"
    text.write_text("no zip")
    with zipfile.ZipFile(other, "w") as archive:
        archive.writestr("deleted/watched.csv", HEAD)
    assert "not a zip file" in failure("import", str(text))
    assert "not a zip file" in failure("import", str(wikidata.folder / "missing.zip"))
    assert "not a Letterboxd export" in failure("import", str(other))


@pytest.mark.parametrize("slow", [httpx.Response(500, text="java.util.concurrent.TimeoutException"), httpx.ReadTimeout("slow")])
def test_a_question_that_is_too_big_says_how_to_ask_for_less(wikidata, slow):
    wikidata.ids = slow
    assert "--since or --by" in failure("search", "drama")


def test_a_search_for_nothing_is_not_sent(wikidata):
    assert "Give a genre or --by" in failure("search")
    assert wikidata.asked == []
