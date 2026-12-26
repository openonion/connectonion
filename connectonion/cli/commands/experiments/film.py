"""Pick tonight's film (#4368): what you liked before, and true facts about films.

What the user liked comes from their own Letterboxd export and stays on this computer. Facts come from Wikidata, which
is in the public domain. TMDB would need a key, and its terms on machine learning have to be cleared with TMDB first.
"""

import csv
import io
import json
import re
import unicodedata
import zipfile
from pathlib import Path
from typing import Optional

import httpx
import typer

from .api import CONTACT, ExperimentError, emit, group, request

film_app = group(
    "film",
    "Films: what you liked before, and films you have not seen by genre, director, length and year. The agent makes the "
    "choice; this gives it the facts.",
    "none for facts, which come from Wikidata (public domain, no key). To bring in what you liked: on letterboxd.com, "
    "Settings > Data > Export your data, then co film import <the zip>",
    'search "science fiction" --under 120',
    writes="import and watched write one file on this computer; nothing is sent to Letterboxd. The rest is read-only.",
)

WIKIDATA = "https://query.wikidata.org/sparql"
LOOKED_AT = 200
NAMES = 'FILTER(LANG(?value) IN ("en", "mul"))'  # mul is Wikidata's label for a name that is the same in every language
FACTS = """SELECT ?film ?what ?value WHERE { VALUES ?film { %s }
  { ?film rdfs:label ?value . BIND("title" AS ?what) """ + NAMES + """ }
  UNION { ?film wdt:P57/rdfs:label ?value . BIND("directors" AS ?what) """ + NAMES + """ }
  UNION { ?film wdt:P136/rdfs:label ?value . BIND("genres" AS ?what) """ + NAMES + """ }
  UNION { ?film wdt:P495/rdfs:label ?value . BIND("countries" AS ?what) """ + NAMES + """ }
  UNION { ?film wdt:P577 ?date . BIND("year" AS ?what) BIND(YEAR(?date) AS ?value) }
  UNION { ?film p:P2047 ?length . ?length a wikibase:BestRank ; psn:P2047/wikibase:quantityAmount ?value .
          BIND("seconds" AS ?what) }
  UNION { ?film wikibase:sitelinks ?value . BIND("wikipedias" AS ?what) } }"""
KINDS = "VALUES ?kind { wd:Q11424 wd:Q29168811 } ?film wdt:P31 ?kind ."  # film, animated feature film
YEAR = typer.Option(None, min=1888, max=2100, help="The year it came out, when several films share the title")


def _path() -> Path:
    from ....environment import global_config_dir

    return global_config_dir() / "films.json"


def _films() -> list:
    return json.loads(_path().read_text(encoding="utf-8")) if _path().exists() else []


def _save(films: list) -> None:
    _path().parent.mkdir(parents=True, exist_ok=True)
    _path().write_text(json.dumps(films, ensure_ascii=False), encoding="utf-8")


def _title(name: str) -> str:
    """Lower case, no accents or punctuation, no leading article: what two spellings of one title have in common."""
    bare = "".join(one for one in unicodedata.normalize("NFKD", name).casefold() if not unicodedata.combining(one))
    return " ".join(re.sub(r"^(the|a|an) ", "", " ".join(re.findall(r"\w+", re.sub("['’]", "", bare)))).split())


def _same(one: dict, other: dict) -> bool:
    """A film shown at a festival in December has two years, so one year apart is still the same film."""
    return _title(one["title"]) == _title(other["title"]) and \
        (not one["year"] or not other["year"] or abs(one["year"] - other["year"]) <= 1)


def _rows(archive: zipfile.ZipFile, name: str) -> list:
    """The export also has deleted/ and orphaned/ folders with files of the same names, so only the exact path counts."""
    if name not in archive.namelist():
        return []
    return list(csv.DictReader(io.StringIO(archive.read(name).decode("utf-8-sig"), newline="")))


def _exported(path: Path) -> list:
    try:
        archive = zipfile.ZipFile(path)
    except (FileNotFoundError, IsADirectoryError, zipfile.BadZipFile):
        raise ExperimentError(f"{path} is not a zip file here. Next: on letterboxd.com, Settings > Data > Export your data, "
                              "and give the zip as it was downloaded") from None
    if "watched.csv" not in archive.namelist():
        raise ExperimentError(f"{path} has no watched.csv, so it is not a Letterboxd export. Next: give the zip as downloaded")
    films = {}
    for name in ("watched.csv", "ratings.csv", "diary.csv", "likes/films.csv", "watchlist.csv"):
        for row in _rows(archive, name):
            year = int(row["Year"]) if row["Year"] else None
            film = films.setdefault((row["Name"], year), {"title": row["Name"], "year": year, "rating": None, "heart": False,
                                                          "watched": None, "seen": False})
            film["seen"] = film["seen"] or name in ("watched.csv", "ratings.csv", "diary.csv")
            film["heart"] = film["heart"] or name == "likes/films.csv"
            if name in ("watched.csv", "diary.csv"):  # the diary has the evening itself, watched.csv the day it was marked
                film["watched"] = max(film["watched"] or "", row.get("Watched Date") or "") or row["Date"]
            if name == "ratings.csv":
                film["rating"] = float(row["Rating"])
    return list(films.values())


@film_app.command("import", epilog="Example: co film import ./letterboxd-export.zip")
def import_export(export: Path = typer.Argument(..., help="The zip that Letterboxd gave you, not unpacked")):
    """Read your own Letterboxd export: films seen, ratings, hearts and watchlist. What you noted with co film watched stays as you said it. Writes one file on this computer."""
    films = _exported(export.expanduser())
    kept = [one for one in _films() if one.get("added_here")]
    _save([film for film in films if not any(_same(film, one) for one in kept)] + kept)
    seen = [one for one in films if one["seen"]]
    emit({"seen": len(seen), "rated": sum(one["rating"] is not None for one in films), "hearts": sum(one["heart"] for one in films),
          "watchlist": len(films) - len(seen), "kept_from_co_film_watched": len(kept), "file": str(_path())})


@film_app.command("liked", epilog="Example: co film liked --since 2025 --min 4.5")
def liked(since: Optional[int] = typer.Option(None, min=1900, max=2100, help="Only films you watched in this year or later"),
          least: float = typer.Option(4, "--min", min=0.5, max=5, help="Stars, out of 5; a heart counts at any rating"),
          limit: int = typer.Option(30, "--limit", "-n", min=1, max=1000, help="How many films")):
    """List the films you rated highly or gave a heart, best first. Read-only."""
    films = _films()
    if not films:
        raise ExperimentError('No films are saved yet. Next: co film import <your Letterboxd export>, or co film watched "Title" --rating 4.5')
    good = [one for one in films if (one["heart"] or (one["rating"] or 0) >= least)
            and (since is None or int((one["watched"] or "0")[:4]) >= since)]
    good.sort(key=lambda one: ((one["rating"] or 0), one["watched"] or ""), reverse=True)
    emit({"films": [{name: one[name] for name in ("title", "year", "rating", "heart", "watched")} for one in good[:limit]],
          "more": max(0, len(good) - limit), "seen_in_all": sum(one["seen"] for one in films)})


@film_app.command("watched", epilog='Example: co film watched "Perfect Days" --year 2023 --rating 4.5')
def watched(title: str = typer.Argument(..., help="The film's title in English"), year: Optional[int] = YEAR,
            rating: Optional[float] = typer.Option(None, min=0.5, max=5, help="Stars, out of 5, in halves"),
            on: Optional[str] = typer.Option(None, "--on", metavar="YYYY-MM-DD", help="The day; today when left out")):
    """Note that you saw a film, so that co film search leaves it out. Letterboxd is not told. Writes one file on this computer."""
    from datetime import date

    if rating is not None and rating * 2 != int(rating * 2):
        raise ExperimentError("--rating goes in halves, such as 4 or 4.5")
    try:
        day = date.fromisoformat(on) if on else date.today()
    except ValueError:
        raise ExperimentError(f"--on {on} is not a day. Next: use a date such as 2026-12-26") from None
    films = _films()
    film = {"title": title, "year": year, "rating": rating, "heart": False, "watched": day.isoformat(), "seen": True}
    before = next((one for one in films if _same(one, film)), None)
    if before:
        film = {**before, "rating": rating if rating is not None else before["rating"], "watched": film["watched"], "seen": True}
    _save([one for one in films if one is not before] + [{**film, "added_here": True}])
    emit({**film, "file": str(_path())})


def _ask(query: str) -> list:
    """Rows from Wikidata's query service. It stops a question after a minute and answers that with a server error."""
    from ...._version import __version__

    try:
        found = request(WIKIDATA, params={"query": " ".join(query.split()), "format": "json"}, timeout=70,
                        headers={"User-Agent": f"connectonion/{__version__} (co film; {CONTACT})"})
    except (ExperimentError, httpx.TimeoutException) as error:
        if isinstance(error, httpx.TimeoutException) or error.status >= 500:
            raise ExperimentError("Wikidata took too long to answer. Next: ask for less with --since or --by, or try again "
                                  "in a minute") from None
        raise
    return [{name: cell["value"] for name, cell in row.items()} for row in found["results"]["bindings"]]


def _facts(ids: list) -> list:
    films = {}
    for row in _ask(FACTS % " ".join(f"wd:{one}" for one in ids)) if ids else []:
        films.setdefault(row["film"], {}).setdefault(row["what"], set()).add(row["value"])
    answer = []
    for page, found in films.items():
        minutes = sorted({round(float(one) / 60) for one in found.get("seconds", [])})
        answer.append({"title": min(found.get("title", {"?"})), "year": min((int(one) for one in found.get("year", [])), default=None),
                       "minutes": minutes[-1] if minutes else None, **({"other_cuts": minutes[:-1]} if minutes[1:] else {}),
                       **{name: sorted(found.get(name, [])) for name in ("directors", "genres", "countries")},
                       "wikipedias": int(min(found.get("wikipedias", {0}))), "page": page.replace("http://", "https://")})
    return sorted(answer, key=lambda film: -film["wikipedias"])


def _text(*words: str) -> str:
    """The words as SPARQL strings, in English and in Wikidata's label for every language."""
    return " ".join(f"{json.dumps(one, ensure_ascii=False)}@{language}" for one in words for language in ("en", "mul"))


def _ids(where: str, limit: int) -> list:
    rows = _ask(f"SELECT DISTINCT ?film ?known WHERE {{ {where} {KINDS} ?film wikibase:sitelinks ?known }} "
                f"ORDER BY DESC(?known) LIMIT {limit}")
    return [row["film"].rsplit("/", 1)[1] for row in rows]


@film_app.command("facts", epilog='Example: co film facts "Perfect Days" --year 2023')
def facts(title: str = typer.Argument(..., help="The exact title in English, capitals too"), year: Optional[int] = YEAR):
    """Look up a film's year, length, directors, genres and countries, and whether you saw it. Its genres are words for co film search. Read-only."""
    found = _facts(_ids(f"VALUES ?name {{ {_text(title)} }} ?film rdfs:label ?name .", 10))
    found = [one for one in found if year is None or one["year"] is None or abs(one["year"] - year) <= 1]
    if not found:
        raise ExperimentError(f'Wikidata has no film called exactly "{title}"{f" from {year}" if year else ""}. Next: check the '
                              "spelling and capitals, or leave --year out")
    mine = _films()
    emit({"films": [{**one, "you": next(({name: old[name] for name in ("seen", "rating", "watched")} for old in mine
                                         if _same(old, one)), None)} for one in found], "source": "Wikidata, CC0"})


@film_app.command("search", epilog='Example: co film search "science fiction" --under 120 --since 1980  |  co film search --by "Wim Wenders"')
def search(genre: Optional[str] = typer.Argument(None, help='A genre in English, such as drama, "film noir" or "science fiction"'),
           by: Optional[str] = typer.Option(None, "--by", help="The director's name, as on Wikipedia"),
           under: Optional[int] = typer.Option(None, "--under", min=1, max=1000, help="At most this many minutes, in every cut"),
           since: Optional[int] = typer.Option(None, "--since", min=1888, max=2100, help="Came out in this year or later"),
           limit: int = typer.Option(10, "--limit", "-n", min=1, max=100, help="How many films")):
    """List films you have not seen, the best known first. Wikidata has no star ratings and no moods like slow: compare with co film liked and judge. Read-only."""
    if not genre and not by:
        raise ExperimentError('Give a genre or --by. Next: co film search "science fiction" --under 120')
    where = f"?film wdt:P577 ?date . FILTER(?date >= \"{since}-01-01T00:00:00Z\"^^xsd:dateTime) " if since else ""
    if genre:
        words = [genre, genre.lower(), genre.capitalize()]
        where += f"VALUES ?genre_name {{ {_text(*dict.fromkeys([*words, *(f'{one} film' for one in words)]))} }} " \
                 "?genre rdfs:label|skos:altLabel ?genre_name . ?film wdt:P136 ?genre . "
    if by:
        where += f"VALUES ?by {{ {_text(by)} }} ?director rdfs:label ?by . ?film wdt:P57 ?director . "
    if under:
        where += f"?film p:P2047/psn:P2047/wikibase:quantityAmount ?seconds . FILTER(?seconds <= {under * 60}) "
    found = _facts(_ids(where, LOOKED_AT))
    if not found:
        raise ExperimentError("Wikidata has no such film. Next: use a genre from co film facts of a film you liked, or drop an option")
    fits = [one for one in found if (not since or (one["year"] or 0) >= since) and (not under or (one["minutes"] or 9999) <= under)]
    mine = _films()
    new = [one for one in fits if not any(old["seen"] and _same(old, one) for old in mine)]
    emit({"films": [{**one, "on_your_watchlist": any(_same(old, one) for old in mine)} for one in new[:limit]],
          "already_seen": len(fits) - len(new), "more": max(0, len(new) - limit), "source": "Wikidata, CC0",
          **({} if mine else {"note": "No seen films are saved, so none could be left out. Next: co film import <export.zip>"})})
