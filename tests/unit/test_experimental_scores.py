"""`co scores` (#4371), offline: one flash for each goal, and no silence that looks like 0:0.

Teams and goals are invented; the form is OpenLigaDB's, whose last change comes in German time without saying so.
"""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import scores as module
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
KICKOFF = datetime(2026, 12, 19, 14, 30, tzinfo=timezone.utc)
HOME, AWAY = {"teamId": 6, "teamName": "FC Harbour"}, {"teamId": 91, "teamName": "Eastgate"}


def goal(home, away, minute, scorer="A. Example", number=1):
    return {"goalID": number, "scoreTeam1": home, "scoreTeam2": away, "matchMinute": minute, "goalGetterName": scorer,
            "isPenalty": False, "isOwnGoal": False}


def match(*goals, touched=60, finished=False, results=(), league="bl1", kickoff=KICKOFF, teams=(HOME, AWAY)):
    """touched is the minute of the last change; None is weeks before the match."""
    changed = kickoff + (timedelta(days=-40) if touched is None else timedelta(minutes=touched))
    german = timedelta(hours=1)
    return {"matchID": 7, "leagueShortcut": league, "leagueName": "A League", "team1": teams[0], "team2": teams[1],
            "matchDateTime": (kickoff + german).strftime("%Y-%m-%dT%H:%M:%S"),
            "matchDateTimeUTC": kickoff.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "lastUpdateDateTime": (changed + german).strftime("%Y-%m-%dT%H:%M:%S.58"),
            "matchIsFinished": finished, "goals": list(goals),
            "matchResults": [{"resultOrderID": n, "pointsTeam1": a, "pointsTeam2": b} for n, (a, b) in enumerate(results)]}


@pytest.fixture
def world(monkeypatch):
    """The clock, OpenLigaDB and the user's command. Every sleep moves the clock; looks are the answers in turn, and the
    last one repeats. world.ran holds the commands that were run."""
    world = SimpleNamespace(now=KICKOFF, team=[match(touched=None)], looks=[], asked=[], ran=[], slept=[])

    def respond(method, url, **kwargs):
        world.asked.append((url, kwargs["headers"]))
        if "getmatchesbyteam" in url:
            return httpx.Response(200, json=world.team)
        answer = world.looks.pop(0) if len(world.looks) > 1 else world.looks[0]
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)

    def sleep(seconds):
        world.slept.append(seconds)
        world.now += timedelta(seconds=seconds)

    def run(words, **kwargs):
        world.ran.append(words)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(module, "_now", lambda: world.now)
    monkeypatch.setattr(module, "time", SimpleNamespace(sleep=sleep))
    monkeypatch.setattr(module.subprocess, "run", run)
    monkeypatch.setattr(module.shutil, "which", lambda name: None if name == "missing" else name)
    return world


def scores(*args):
    result = runner.invoke(app, ["scores", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]


def failure(*args):
    error = runner.invoke(app, ["scores", *args]).exception
    assert isinstance(error, ExperimentError), error
    return str(error)


def events(lines):
    return [line["event"] for line in lines if line["event"] != "ran"]


def test_a_match_nobody_typed_in_has_no_score(world):
    world.now += timedelta(minutes=50)
    [answer] = scores("live", "harbour")
    assert answer["score"] is None
    assert "not 0:0" in answer["doubt"]


def test_nil_nil_is_a_score_once_somebody_touched_the_match(world):
    world.now += timedelta(minutes=50)
    world.team = [match(touched=1)]
    [answer] = scores("live", "harbour")
    assert (answer["score"], answer["doubt"], answer["last_change"]) == ([0, 0], None, "2026-12-19T14:31:00Z")


def test_a_list_that_went_quiet_is_in_doubt_though_it_has_a_score(world):
    world.now += timedelta(minutes=100)
    world.team = [match(goal(1, 0, 10), touched=11)]
    [answer] = scores("live", "harbour")
    assert answer["score"] == [1, 0] and "goals may be missing" in answer["doubt"]


def test_the_command_runs_once_for_each_goal_of_the_team(world):
    one, two = match(goal(1, 0, 10)), match(goal(1, 0, 10), goal(1, 1, 30), goal(2, 1, 31, "B. Example"))
    world.looks = [match(touched=1), one, one, two, match(*two["goals"], finished=True, results=[(1, 0), (2, 1)])]
    lines = scores("watch", "FC Harbour", "--run", "lamp {team} {score} {scorer}")
    assert world.ran == [["lamp", "FC Harbour", "1-0", "A. Example"], ["lamp", "FC Harbour", "2-1", "B. Example"]]
    assert events(lines) == ["watching", "goal", "goal", "goal", "finished"]
    assert (lines[-1]["score"], lines[-1]["goals_counted"], lines[-1]["calls"]) == ([2, 1], 2, 5)


def test_both_counts_the_other_team_too(world):
    world.looks = [match(goal(0, 1, 10), finished=True)]
    scores("watch", "FC Harbour", "--run", "lamp {team}", "--both")
    assert world.ran == [["lamp", "Eastgate"]]


def test_goals_from_before_the_start_do_not_count(world):
    world.now += timedelta(minutes=61)
    world.team = [match(goal(1, 0, 10))]
    world.looks = [match(goal(1, 0, 10)), match(goal(1, 0, 10), finished=True)]
    assert events(scores("watch", "harbour", "--run", "lamp")) == ["watching", "finished"]
    assert world.ran == []


def test_a_goal_typed_in_again_with_a_new_id_does_not_run_twice_and_a_later_one_does(world):
    world.looks = [match(goal(1, 0, 10)), match(touched=12), match(goal(1, 0, 10, number=2)), match(touched=20),
                   match(goal(1, 0, 40, number=3)), match(goal(1, 0, 40, number=3), finished=True)]
    lines = scores("watch", "harbour", "--run", "lamp")
    assert events(lines) == ["watching", "goal", "taken_back", "typed_in_again", "taken_back", "goal", "finished"]
    assert len(world.ran) == 2


@pytest.mark.parametrize("broken", [httpx.ConnectError("gone"), httpx.Response(503), httpx.Response(200, text="<html>"),
                                    httpx.Response(200, json={"message": "maintenance"})])
def test_a_broken_answer_is_said_once_runs_nothing_and_the_goal_from_the_gap_is_not_lost(world, broken):
    world.looks = [match(touched=1), broken, broken, match(goal(1, 0, 10)), match(goal(1, 0, 10), finished=True)]
    lines = scores("watch", "harbour", "--run", "lamp")
    assert events(lines) == ["watching", "lost", "back", "goal", "finished"]
    assert len(world.ran) == 1
    assert world.slept[3:5] == [120, 240]


def test_silence_during_the_match_is_said_aloud(world):
    world.looks = [match(touched=None)] * 15 + [match(goal(1, 0, 10)), match(goal(1, 0, 10), finished=True)]
    assert events(scores("watch", "harbour")) == ["watching", "in_doubt", "goal", "trusted_again", "finished"]


def test_a_match_that_never_ends_in_the_list_is_a_failure_and_not_nil_nil(world):
    world.looks = [match(touched=None)]
    assert "its score is unknown" in failure("watch", "harbour", "--every", "600")


def test_the_delay_comes_before_the_command(world):
    world.looks = [match(goal(1, 0, 10), finished=True)]
    scores("watch", "harbour", "--run", "lamp", "--delay", "40")
    assert world.slept == [0, 60, 40]


def test_a_name_from_the_list_cannot_become_an_option(world):
    world.looks = [match(goal(1, 0, 10, "--yes"), finished=True)]
    scores("watch", "harbour", "--run", "say {scorer}")
    assert world.ran == [["say", "yes"]]


def test_a_program_that_is_not_there_is_refused_before_anything_is_asked(world):
    assert "no program called missing" in failure("watch", "harbour", "--run", "missing red")
    assert world.asked == []


def test_a_match_tomorrow_is_named_and_not_waited_for(world):
    world.team = [match(touched=None, kickoff=KICKOFF + timedelta(days=1))]
    assert "2026-12-20T14:30:00Z" in failure("watch", "harbour")
    world.team = [match(touched=None, kickoff=KICKOFF + timedelta(minutes=20))]
    world.looks = [match(finished=True)]
    scores("watch", "harbour")
    assert world.slept[0] == 1200


def test_the_same_match_in_two_lists_needs_a_league(world):
    world.team = [match(touched=None), match(touched=None, league="mycopy")]
    assert "bl1, mycopy" in failure("live", "harbour")
    assert scores("live", "harbour", "--league", "BL1")[0]["league"] == "bl1"


def test_a_part_of_two_names_lists_both_and_a_full_name_wins(world):
    women = {"teamId": 92, "teamName": "FC Harbour Women"}
    world.team = [match(touched=1), match(touched=1, teams=(women, AWAY))]
    assert "FC Harbour, FC Harbour Women" in failure("live", "harbour")
    assert scores("live", "fc harbour")[0]["match"] == "FC Harbour - Eastgate"


def test_next_shows_how_late_the_last_scores_were(world):
    world.now += timedelta(days=3)
    late, never = match(goal(1, 0, 10), touched=1476, finished=True), match(touched=None, league="mycopy")
    world.team = [late, never, match(touched=None, kickoff=KICKOFF + timedelta(days=7))]
    [answer] = scores("next", "harbour")
    assert [one["last_change_hours_after_kickoff"] for one in answer["last"]] == [24.6, None]
    assert [one["kickoff"] for one in answer["next"]] == ["2026-12-26T14:30:00Z"]
    assert "ODbL" in answer["source"]


def test_openligadb_is_told_who_asks_and_a_name_stays_one_part_of_the_address(world):
    world.team = []
    assert "no match" in failure("next", "a/b?c")
    [(url, headers)] = world.asked
    assert url == "https://api.openligadb.de/getmatchesbyteam/a%2Fb%3Fc/2/4"
    assert headers["User-Agent"].startswith("connectonion/")
