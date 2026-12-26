"""A goal turns the lights on (#4371): football scores from OpenLigaDB, which volunteers type in while they watch.

A match nobody types in looks like 0:0 in the raw answer. Here it has no score until somebody has touched it since kick-off.
"""

import shlex
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx
import typer

from .api import CONTACT, ExperimentError, emit, group, request, segment

scores_app = group(
    "scores",
    "Football scores, and a command that runs when your team scores, such as one that turns a lamp red.",
    "none, no key. Scores come from OpenLigaDB (ODbL 1.0), typed in by volunteers, so a goal can show up "
    "minutes later, and in some leagues the next day. co scores next shows how late they were for your team",
    'watch "Bayer 04 Leverkusen" --run "co light set light.desk red"',
    writes="next and live are read-only. watch runs your own command, once for each goal.",
)

API = "https://api.openligadb.de"
SOURCE = "OpenLigaDB (www.openligadb.de), ODbL 1.0"
LONGEST = timedelta(hours=4)  # from kick-off, with extra time, penalties and a delay
UNTOUCHED = timedelta(minutes=10)
QUIET = timedelta(minutes=70)  # the half-time score alone breaks the longest gap in a normal match
TEAM = typer.Argument(..., help='The team, such as "Arsenal". If several fit, use the full name from the message')
LEAGUE = typer.Option(None, "--league", help="Only this league, as co scores next names it, such as bl1, pl or ucl")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ask(path: str):
    from ...._version import __version__

    return request(f"{API}/{path}", headers={"User-Agent": f"connectonion/{__version__} (co scores; {CONTACT})"})


def _match(raw: dict) -> dict:
    """One match. score is None while nobody has touched it since kick-off, however much 0:0 the raw answer looks."""
    def when(text):
        return datetime.fromisoformat(text[:19]).replace(tzinfo=timezone.utc)

    kickoff = when(raw["matchDateTimeUTC"])
    # The last change is in German time without saying so, and so is matchDateTime: their distance is the time zone.
    changed = when(raw["lastUpdateDateTime"]) - (when(raw["matchDateTime"]) - kickoff)
    goals = sorted(raw["goals"], key=lambda goal: goal["scoreTeam1"] + goal["scoreTeam2"])
    results = sorted(raw["matchResults"], key=lambda result: result["resultOrderID"])
    if goals:
        score = [goals[-1]["scoreTeam1"], goals[-1]["scoreTeam2"]]
    elif results:
        score = [results[-1]["pointsTeam1"], results[-1]["pointsTeam2"]]
    else:
        score = [0, 0] if changed > kickoff else None
    return {"id": raw["matchID"], "league": raw["leagueShortcut"], "league_name": raw["leagueName"], "kickoff": kickoff,
            "changed": changed, "finished": raw["matchIsFinished"], "score": score, "goals": goals,
            "ids": [raw["team1"]["teamId"], raw["team2"]["teamId"]],
            "teams": [raw["team1"]["teamName"], raw["team2"]["teamName"]]}


def _matches(team: str, league: Optional[str], weeks: int) -> tuple:
    """(the team's ID, its matches from last week on). Anybody can add a league, so copies of a league exist."""
    if not team.strip():
        raise ExperimentError('Give a team. Next: co scores next "Arsenal"')
    found = [_match(raw) for raw in _ask(f"getmatchesbyteam/{segment(team.strip())}/2/{weeks}")]
    found = [one for one in found if not league or one["league"].casefold() == league.casefold()]
    names = {number: name for one in found for number, name in zip(one["ids"], one["teams"])
             if team.strip().casefold() in name.casefold()}
    exact = {number: name for number, name in names.items() if name.casefold() == team.strip().casefold()}
    names = exact or names
    if not names:
        raise ExperimentError(f'OpenLigaDB has no match of "{team}"{f" in {league}" if league else ""} in these weeks. Next: try a '
                              "shorter or the German name, or leave --league out")
    if len(names) > 1:
        raise ExperimentError(f'"{team}" fits {len(names)} teams: {", ".join(sorted(names.values()))}. Next: use one full name')
    mine = next(iter(names))
    return mine, sorted((one for one in found if mine in one["ids"]), key=lambda one: one["kickoff"])


def _on(matches: list, soon: timedelta = timedelta(0)) -> dict:
    """The one match being played now, or starting within soon."""
    now = _now()
    on = [one for one in matches if one["kickoff"] - soon <= now < one["kickoff"] + LONGEST and not one["finished"]]
    if not on:
        coming = next((one for one in matches if one["kickoff"] > now), None)
        when = f" The next one is {' - '.join(coming['teams'])} at {_time(coming['kickoff'])}." if coming else ""
        raise ExperimentError(f"No match is on now.{when} Next: run this again at kick-off, or co scores next --help")
    if len(on) > 1:
        raise ExperimentError(f"This match is in {len(on)} lists: {', '.join(one['league'] for one in on)}. Next: add --league; "
                              "co scores next shows which list was kept up to date")
    return on[0]


def _time(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


def _public(one: dict) -> dict:
    return {"match": " - ".join(one["teams"]), "league": one["league"], "league_name": one["league_name"],
            "kickoff": _time(one["kickoff"])}


def _doubt(one: dict) -> Optional[str]:
    """Why this score may be behind, or None. A feed that stopped looks exactly like a match without goals."""
    now = _now()
    if one["score"] is None and now > one["kickoff"] + UNTOUCHED:
        return "Nobody has typed anything in since kick-off, so the score is unknown. This is not 0:0."
    if not one["finished"] and now - max(one["changed"], one["kickoff"]) > QUIET:
        return "Nothing was typed in for over 70 minutes, so goals may be missing."
    return None


@scores_app.command("next", epilog='Example: co scores next "Arsenal"  |  co scores next "Leverkusen" --league bl1')
def coming(team: str = TEAM, league: Optional[str] = LEAGUE,
           weeks: int = typer.Option(4, "--weeks", min=1, max=30, help="How far ahead to look")):
    """List a team's next matches in UTC, and how many hours after kick-off its last matches were still being typed in. A match lasts about 2 hours, so 2 to 3 is good, and 20 means that watch would be a day late. Read-only."""
    _, matches = _matches(team, league, weeks)
    now = _now()
    past = [one for one in matches if one["kickoff"] + LONGEST < now]
    emit({"next": [_public(one) for one in matches if one["kickoff"] > now],
          "last": [{**_public(one), "score": one["score"], "finished": one["finished"], "last_change_hours_after_kickoff":
                    round((one["changed"] - one["kickoff"]).total_seconds() / 3600, 1) if one["score"] else None} for one in past],
          "source": SOURCE})


@scores_app.command("live", epilog='Example: co scores live "Leverkusen" --league bl1')
def live(team: str = TEAM, league: Optional[str] = LEAGUE):
    """Show the score of the match a team is playing now. score is null, never 0:0, when nobody has typed anything in; doubt says why a score may be behind. Read-only."""
    one = _on(_matches(team, league, 1)[1])
    emit({**_public(one), "score": one["score"], "goals": [_goal(goal) for goal in one["goals"]],
          "last_change": _time(one["changed"]), "doubt": _doubt(one), "source": SOURCE})


def _goal(goal: dict) -> dict:
    return {"score": [goal["scoreTeam1"], goal["scoreTeam2"]], "minute": goal["matchMinute"], "scorer": goal["goalGetterName"],
            "penalty": bool(goal["isPenalty"]), "own_goal": bool(goal["isOwnGoal"])}


def _say(event: str, **more) -> None:
    emit({"event": event, "at": _time(_now().replace(microsecond=0)), **more})
    sys.stdout.flush()


def _changes(one: dict, before: list, known: set) -> list:
    """Every goal since before, and every goal taken back. known holds the goals already told, so that one which somebody
    deleted and typed in again is not told as a new goal: it has another ID then, and the same score and minute."""
    found = []
    for side, (now, then) in enumerate(zip(one["score"], before)):
        for count in range(then + 1, now + 1):
            goal = next((goal for goal in one["goals"] if goal[f"scoreTeam{side + 1}"] == count), None)
            told = _goal(goal) if goal else {"score": one["score"], "minute": None}
            mark = (side, count, told["minute"])
            found.append({"event": "typed_in_again" if mark in known else "goal", "team": one["teams"][side], **told})
            known.update({mark} if told["minute"] else {})
        found += [{"event": "taken_back", "team": one["teams"][side], "score": one["score"]}] * max(0, then - now)
    return found


def _start(words: list, goal: dict) -> None:
    """Run the user's command without a shell. The names were typed by strangers, so they never start an option."""
    values = {"{team}": goal["team"], "{score}": "-".join(map(str, goal["score"])),
              "{scorer}": goal.get("scorer") or ""}
    for mark, value in values.items():
        words = [word.replace(mark, value.lstrip("-")) for word in words]
    try:
        code = subprocess.run(words, stdin=subprocess.DEVNULL, stdout=sys.stderr, timeout=60).returncode
    except subprocess.TimeoutExpired:
        code = "stopped after 60 seconds"
    _say("ran", exit_code=code)


def _follow(one: dict, teams: list, words: list, every: int, delay: int) -> None:
    """Look, compare, run. A look that fails, or a match nobody types in, changes nothing and is said aloud once."""
    before, known, doubt, failures, calls, count = one["score"] or [0, 0], set(), None, 0, 0, 0
    while _now() < one["kickoff"] + LONGEST:
        time.sleep(max(every, min(every * 2 ** failures, 240)))  # OpenLigaDB asks for growing waits after an error
        calls += 1
        try:
            one = _match(_ask(f"getmatchdata/{one['id']}"))
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:  # no answer, or one that is not a match
            failures += 1
            if failures == 1:
                _say("lost", why=type(error).__name__, note="The score is unknown until the event back. No command is run.")
            continue
        if failures:
            _say("back", after_failed_calls=failures)
            failures = 0
        changes = _changes(one, before, known) if one["score"] else []
        before = one["score"] or before
        for change in changes:
            _say(**change)
        goals = [change for change in changes if change["event"] == "goal" and change["team"] in teams]
        count += len(goals)
        if goals and words:
            time.sleep(delay)
            for goal in goals:
                _start(words, goal)
        if one["finished"]:
            return _say("finished", score=one["score"], goals_counted=count, calls=calls, source=SOURCE)
        if _doubt(one) != doubt:
            doubt = _doubt(one)
            _say("in_doubt", note=doubt) if doubt else _say("trusted_again", score=one["score"])
    raise ExperimentError("Four hours after kick-off OpenLigaDB still has no end of this match, so its score is unknown. Next: "
                          "co scores next, and look at last")


@scores_app.command("watch", epilog='Example: co scores watch "Bayer 04 Leverkusen" --run "co light set light.desk red" --delay 40')
def watch(team: str = TEAM, league: Optional[str] = LEAGUE,
          run: Optional[str] = typer.Option(None, "--run", help="Your command, run without a shell; {team}, {score} and {scorer} "
                                                                "are filled in. Left out, goals are only printed"),
          both: bool = typer.Option(False, "--both", help="Run it for the other team's goals too"),
          delay: int = typer.Option(0, "--delay", min=0, max=600, help="Seconds to wait after a goal, so it does not spoil late television"),
          every: int = typer.Option(60, "--every", min=30, max=600, help="Seconds between looks. OpenLigaDB asks for at least 30 to 60")):
    """Follow one match until it ends and print one JSON line for each event: goal, taken_back, typed_in_again, in_doubt, lost, back, finished. Runs your command once for each goal; goals from before the start do not count. Start it at most 30 minutes before kick-off. Ctrl-C stops it."""
    words = shlex.split(run) if run else []
    if words and not shutil.which(words[0]):
        raise ExperimentError(f"--run: there is no program called {words[0]}. Next: check the command by running it yourself")
    mine, matches = _matches(team, league, 1)
    one = _on(matches, soon=timedelta(minutes=30))
    _say("watching", **_public(one), score=one["score"], calls_every_seconds=every)
    time.sleep(max(0, (one["kickoff"] - _now()).total_seconds()))
    _follow(one, one["teams"] if both else [one["teams"][one["ids"].index(mine)]], words, every, delay)
