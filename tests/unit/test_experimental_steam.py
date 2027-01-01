"""`co steam` (#4290), offline: the user's own library, and what an empty answer from Steam means."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
ME = "76561190000000001"
GAMES = [
    {"appid": 10, "name": "Night Train", "playtime_forever": 2711, "playtime_2weeks": 95, "rtime_last_played": 1766600000,
     "has_community_visible_stats": True},
    {"appid": 11, "name": "Night Train II", "playtime_forever": 0, "rtime_last_played": 0, "has_community_visible_stats": True},
    {"appid": 12, "name": "Tiny Farm", "playtime_forever": 600, "rtime_last_played": 1677310875},
    {"appid": 13, "name": "Old Maze", "playtime_forever": 12, "rtime_last_played": 86400},
]
MINE = [{"apiname": "A", "achieved": 1, "name": "All Aboard", "description": "Leave the station"},
        {"apiname": "B", "achieved": 0, "name": "Ghost Car", "description": ""},
        {"apiname": "C", "achieved": 0, "name": "On Time", "description": "Arrive before dawn"}]
SHARE = [{"name": "A", "percent": "80.1"}, {"name": "B", "percent": "1.2"}, {"name": "C", "percent": 40.29}]


@pytest.fixture
def valve(monkeypatch, tmp_path):
    """Steam, with answers a test can replace. valve.calls holds every address, its parameters and headers."""
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(tmp_path / "config"))
    valve = SimpleNamespace(calls=[], settings={"STEAM_API_KEY": "secret-key", "STEAM_ID": ME}, answers={
        "GetOwnedGames": {"response": {"game_count": len(GAMES), "games": GAMES}},
        "GetRecentlyPlayedGames": {"response": {"total_count": 1, "games": GAMES[:1]}},
        "GetNumberOfCurrentPlayers": {"response": {"player_count": 4123, "result": 1}},
        "GetNewsForApp": {"appnews": {"newsitems": [{"title": "Patch 2", "url": "https://example.com/2", "date": 1766000000}]}},
        "GetPlayerAchievements": {"playerstats": {"achievements": MINE, "success": True}},
        "GetGlobalAchievementPercentagesForApp": {"achievementpercentages": {"achievements": SHARE}},
    })

    def respond(method, url, **kwargs):
        valve.calls.append((method, url, kwargs))
        answer = valve.answers[url.rstrip("/").split("/")[-2]]
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: valve.settings.get(name))
    return valve


def steam(*args):
    result = runner.invoke(app, ["steam", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["steam", *args]).exception
    assert isinstance(error, ExperimentError), error
    return str(error)


def names(answer):
    return [game["name"] for game in answer["games"]]


def test_the_least_played_game_comes_first(valve):
    answer = steam("library", "--sort", "least-played")
    assert names(answer) == ["Night Train II", "Old Maze", "Tiny Farm", "Night Train"]
    assert (answer["owned"], answer["never_played"], answer["more"]) == (4, 1, 0)


def test_the_longest_untouched_game_comes_first_and_an_unknown_day_is_not_1970(valve):
    games = steam("library", "--sort", "last-played")["games"]
    assert [game["last_played"] for game in games] == [None, None, "2023-02-25", "2025-12-24"]


def test_a_short_list_says_how_many_more_there_are(valve):
    answer = steam("library", "-n", "1")
    assert (names(answer), answer["more"]) == (["Night Train"], 3)


def test_sorting_again_does_not_ask_steam_again_until_fresh(valve):
    steam("library")
    steam("library", "--sort", "name")
    assert len(valve.calls) == 1
    steam("library", "--fresh")
    assert len(valve.calls) == 2


def test_another_account_does_not_get_the_saved_list(valve):
    steam("library")
    valve.settings["STEAM_ID"] = "76561190000000002"
    steam("library")
    assert [call[2]["params"]["steamid"] for call in valve.calls] == [ME, "76561190000000002"]


def test_a_hidden_library_is_an_error_and_is_not_saved(valve):
    shown = valve.answers["GetOwnedGames"]
    valve.answers["GetOwnedGames"] = {"response": {}}
    error = failure("library")
    assert "not the same as having no games" in error and "Game details: Public" in error
    valve.answers["GetOwnedGames"] = shown
    assert steam("library")["owned"] == 4


def test_a_library_with_no_games_is_an_answer(valve):
    valve.answers["GetOwnedGames"] = {"response": {"game_count": 0}}
    assert steam("library")["games"] == []


def test_recent_is_the_last_two_weeks(valve):
    assert steam("recent")["games"] == [{"id": 10, "name": "Night Train", "hours_last_2_weeks": 1.6, "hours": 45.2}]
    valve.answers["GetRecentlyPlayedGames"] = {"response": {"total_count": 0}}
    assert steam("recent")["games"] == []


def test_an_exact_title_wins_over_its_sequel(valve):
    answer = steam("game", "night train")
    assert (answer["id"], answer["playing_now"], answer["store"]) == (10, 4123, "https://store.steampowered.com/app/10/")
    assert answer["news"] == [{"date": "2025-12-17", "title": "Patch 2", "url": "https://example.com/2"}]


def test_a_name_that_fits_two_games_lists_both(valve):
    assert "Night Train (10), Night Train II (11)" in failure("game", "train")
    assert steam("game", "11")["name"] == "Night Train II"


def test_a_game_the_user_does_not_own_is_not_looked_up(valve):
    assert "co steam library --sort name" in failure("game", "Somebody Else's Game")
    assert len(valve.calls) == 1


def test_what_is_left_starts_with_what_most_players_have(valve):
    answer = steam("achievements", "10")
    assert (answer["unlocked"], answer["of"]) == (1, 3)
    assert [one["name"] for one in answer["left"]] == ["On Time", "Ghost Car"]
    assert answer["left"][0]["players_percent"] == 40.3
    assert answer["left"][1]["how"] == "hidden until you unlock it"


def test_a_game_without_achievements_says_so_before_asking(valve):
    assert "has no achievements" in failure("achievements", "tiny")
    assert len(valve.calls) == 1


def test_a_steam_name_is_refused_before_anything_is_asked(valve):
    valve.settings["STEAM_ID"] = "gordon"
    assert "17-digit" in failure("library")
    assert valve.calls == []


def test_the_key_travels_in_a_header_and_never_in_the_address_or_an_error(valve):
    valve.answers["GetOwnedGames"] = httpx.Response(401, text="<html>secret-key</html>")
    error = failure("library")
    method, url, sent = valve.calls[0]
    assert sent["headers"] == {"x-webapi-key": "secret-key"}
    assert "secret-key" not in url + str(sent["params"]) + error
    assert "co env set STEAM_API_KEY" in error
