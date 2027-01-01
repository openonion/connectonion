"""Your Steam games (#4290): what you own, what you played, and what is left to unlock.

Valve's terms allow reading a person's data only when that person asks, so only the user's own account is read.
"""

import json
import re
import time
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

import typer

from .api import ExperimentError, emit, group, key, request

steam_app = group(
    "steam",
    "Steam: your games, what you played lately, and which achievements are left. Uses Valve's Steam Web API; Valve did "
    "not make or approve this.",
    "make a key at https://steamcommunity.com/dev/apikey (it asks for a domain name) and save it with "
    "co env set STEAM_API_KEY <key> --secret. Your Steam ID is the 17-digit number under your name on the Account "
    "details page in Steam: co env set STEAM_ID <number>. Steam allows 100,000 calls a day",
    "library --sort least-played",
    writes="Read-only: it buys, trades and sends nothing. The game list is saved on this computer for an hour.",
)

API = "https://api.steampowered.com"
STORE = "https://store.steampowered.com/app"
KEEP_SECONDS = 3600
STEAM_OPENED = 1063152000  # September 2003. Steam gives 0 or a day in 1970 when it does not know the date
SORTS = {
    "least-played": lambda game: (game["hours"], game["name"].casefold()),
    "most-played": lambda game: (-game["hours"], game["name"].casefold()),
    "last-played": lambda game: (game["last_played"] or "", game["name"].casefold()),
    "name": lambda game: game["name"].casefold(),
}
Sort = Enum("Sort", {name: name for name in SORTS}, type=str)
GAME = typer.Argument(..., help="Part of the name of a game you own, or an app ID from co steam library")
PRIVACY = "Edit Profile > Privacy Settings > Game details: Public"


def _steam(path: str, **params) -> dict:
    """The key goes in a header, which Valve documents, so that it is never part of an address."""
    try:
        return request(f"{API}/{path}/", params=params, headers={"x-webapi-key": key("STEAM_API_KEY")})
    except ExperimentError as error:
        if error.status in (401, 403):
            raise ExperimentError("Steam refused this. The key is wrong or was revoked, or the profile hides it. Next: "
                                  "check the key at https://steamcommunity.com/dev/apikey, then co env set STEAM_API_KEY "
                                  f"<key> --secret; or in Steam, {PRIVACY}", status=error.status) from None
        raise


def _me() -> str:
    me = key("STEAM_ID")
    if not re.fullmatch(r"7656\d{13}", me, re.ASCII):
        raise ExperimentError("STEAM_ID must be the 17-digit number that starts with 7656, not a name. Next: in Steam, "
                              "click your name, then Account details, and co env set STEAM_ID <number>")
    return me


def _day(stamp: Optional[int]) -> Optional[str]:
    return datetime.fromtimestamp(stamp, timezone.utc).date().isoformat() if (stamp or 0) > STEAM_OPENED else None


def _game(raw: dict) -> dict:
    return {"id": raw["appid"], "name": raw.get("name") or f"app {raw['appid']}",
            "hours": round(raw.get("playtime_forever", 0) / 60, 1),
            "hours_last_2_weeks": round(raw.get("playtime_2weeks", 0) / 60, 1),
            "last_played": _day(raw.get("rtime_last_played")),
            "has_stats": bool(raw.get("has_community_visible_stats"))}


def _games(method: str, count: str, **params) -> list:
    """What Steam lists for the user. Its answer for a hidden list is an empty one, with not even a count of 0."""
    answer = _steam(f"IPlayerService/{method}/v1", steamid=_me(), **params)["response"]
    if count not in answer:
        raise ExperimentError("Steam gave no game list, which is not the same as having no games. Most often STEAM_ID is "
                              "not the account that made the key, and that profile hides its games. Next: check both; or in "
                              f"Steam, {PRIVACY}. If both are right, try again later: Steam sometimes does this for a while")
    return [_game(raw) for raw in answer.get("games", [])]


def _library(fresh: bool = False) -> list:
    """Every game the user owns, asked at most once an hour."""
    from ....environment import global_config_dir

    path = global_config_dir() / f"steam-library-{_me()}.json"
    if not fresh and path.exists() and time.time() - path.stat().st_mtime < KEEP_SECONDS:
        return json.loads(path.read_text(encoding="utf-8"))
    games = _games("GetOwnedGames", "game_count", include_appinfo=1, include_played_free_games=1)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(games), encoding="utf-8")
    return games


def _find(name: str) -> dict:
    games = _library()
    found = [one for one in games if name == str(one["id"])] \
        or [one for one in games if one["name"].casefold() == name.casefold()] \
        or [one for one in games if name.casefold() in one["name"].casefold()]
    if not found:
        raise ExperimentError(f'No game you own is called "{name}". Next: co steam library --sort name -n 1000, or add '
                              "--fresh there if you bought it in the last hour")
    if len(found) > 1:
        some = ", ".join(f"{one['name']} ({one['id']})" for one in found[:8])
        raise ExperimentError(f'{len(found)} of your games have "{name}" in the name: {some}. Next: use the ID in brackets')
    return found[0]


@steam_app.command("library", epilog="Example: co steam library --sort least-played -n 20")
def library(sort: Sort = typer.Option(Sort["most-played"], "--sort", help="last-played puts the longest untouched first"),
            limit: int = typer.Option(50, "--limit", "-n", min=1, max=5000, help="How many games"),
            fresh: bool = typer.Option(False, "--fresh", help="Ask Steam again, not the list saved in the last hour")):
    """List the games you own with the hours you played and the last day you did. Price and sales are not in Steam's API. Read-only."""
    games = sorted(_library(fresh), key=SORTS[sort.value])
    emit({"owned": len(games), "never_played": sum(not one["hours"] for one in games), "games": games[:limit],
          "more": max(0, len(games) - limit)})


@steam_app.command("recent", epilog="Example: co steam recent")
def recent():
    """List what you played in the last two weeks, most hours first. Read-only."""
    games = _games("GetRecentlyPlayedGames", "total_count")
    emit({"games": [{name: one[name] for name in ("id", "name", "hours_last_2_weeks", "hours")}
                    for one in sorted(games, key=lambda one: -one["hours_last_2_weeks"])]})


@steam_app.command("game", epilog='Example: co steam game "Hades"')
def game(name: str = GAME,
         news: int = typer.Option(3, "--news", min=0, max=20, help="How many of the latest news titles")):
    """Show one game you own: your hours, how many people play it now, the latest news, and its store page for the price. Read-only."""
    one = _find(name)
    playing = _steam("ISteamUserStats/GetNumberOfCurrentPlayers/v1", appid=one["id"])["response"].get("player_count")
    items = _steam("ISteamNews/GetNewsForApp/v2", appid=one["id"], count=news, maxlength=1)["appnews"]["newsitems"] if news else []
    emit({**one, "playing_now": playing, "store": f"{STORE}/{one['id']}/",
          "news": [{"date": _day(item["date"]), "title": item["title"], "url": item["url"]} for item in items]})


@steam_app.command("achievements", epilog='Example: co steam achievements "Hades" -n 5')
def achievements(name: str = GAME,
                 limit: int = typer.Option(10, "--limit", "-n", min=1, max=500, help="How many of the locked ones"),
                 language: str = typer.Option("english", "--language", help="Steam's word for it, such as schinese or german")):
    """Count what you unlocked in one game and list what is left, starting with what most players have. Read-only."""
    one = _find(name)
    if not one["has_stats"]:
        raise ExperimentError(f"{one['name']} has no achievements on Steam. Next: co steam game {one['id']}")
    mine = _steam("ISteamUserStats/GetPlayerAchievements/v1", steamid=_me(), appid=one["id"], l=language)["playerstats"]
    everyone = _steam("ISteamUserStats/GetGlobalAchievementPercentagesForApp/v2", gameid=one["id"])["achievementpercentages"]
    share = {item["name"]: round(float(item["percent"]), 1) for item in everyone["achievements"]}
    every = mine.get("achievements", [])
    left = [{"name": item.get("name") or item["apiname"], "how": item.get("description") or "hidden until you unlock it",
             "players_percent": share.get(item["apiname"])} for item in every if not item["achieved"]]
    left.sort(key=lambda item: -(item["players_percent"] or 0))
    emit({"game": one["name"], "hours": one["hours"], "unlocked": len(every) - len(left), "of": len(every),
          "left": left[:limit], "more": max(0, len(left) - limit)})
