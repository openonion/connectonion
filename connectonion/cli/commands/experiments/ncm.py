"""co ncm (#4245): search and play NetEase Cloud Music (网易云音乐), through NetEase's own program ncm-cli."""

import json
import re

import typer

from ...typer_groups import _OneSuggestion
from .api import ExperimentError, emit, group, mutation
from .native import Official

NCM = Official("ncm-cli", "ncm-cli login", package="@music163/ncm-cli")
KEY_PAGE = "https://developer.music.163.com/st/developer/apply/account?type=INDIVIDUAL"
STEPS = {  # what ncm-cli says, and what helps
    "API key": f"apply for a key at {KEY_PAGE}, then ncm-cli configure",
    "登录|未授权": "ncm-cli login",
    "unknown command": "ncm-cli login. NetEase's servers give ncm-cli its search and playlist commands, so it needs a sign-in and a network",
    "mpv": "install the player: brew install mpv, or sudo apt install mpv",
}

ncm_app = group(
    "ncm", "search and play NetEase Cloud Music (网易云音乐).",
    "npm install -g @music163/ncm-cli, a developer key from NetEase, ncm-cli configure, ncm-cli login",
    'search "Joe Hisaishi"',
    writes="search, daily and state are read-only, play and stop act on this computer's speakers at once, and a playlist is "
           "made only with --yes. For the queue, volume, podcasts and uploads: ncm-cli commands.")
playlist_app = typer.Typer(cls=_OneSuggestion, no_args_is_help=True, epilog='Example: co ncm playlist create "Focus"',
                           help="Make a playlist in the account. Creates it with --yes. For the rest: ncm-cli playlist --help.")
ncm_app.add_typer(playlist_app, name="playlist")


def _ncm(*words: str):
    """ncm-cli exits with 0 when it refuses, and says so in its answer."""
    try:
        answer = NCM.ask(*words)
    except json.JSONDecodeError:
        raise ExperimentError(f"ncm-cli did not answer in JSON. Next: ncm-cli {words[0]} --help")
    except ExperimentError as error:
        raise _with_step(str(error))
    if isinstance(answer, dict) and (answer.get("success") is False or answer.get("code") not in (None, 0, 200)):
        said = answer.get("message") or answer.get("msg") or f"code {answer.get('code')}"
        raise _with_step(f"ncm-cli answered: {str(said).rstrip('.。')}. Next: ncm-cli {words[0]} --help")
    return answer


def _with_step(text: str) -> ExperimentError:
    said, _, step = text.rpartition(" Next: ")
    known = next((better for sign, better in STEPS.items() if said.startswith("ncm-cli answered") and re.search(sign, said)), step)
    return ExperimentError(f"{said} Next: {known}")


@ncm_app.command("search", epilog='Example: co ncm search "Joe Hisaishi"')
def search(words: str = typer.Argument(..., help="Song, artist or both")):
    """Search songs. Each has two IDs, which play needs, and one with visible: false cannot be played. Read-only."""
    if not words.strip() or words.startswith("-"):
        raise ExperimentError('Start with a word. Next: co ncm search "Joe Hisaishi"')
    # NetEase's guide wants a summary of the user's request with every command. This one holds nothing else of theirs.
    emit(_ncm("search", "song", "--keyword", words, "--userInput", f"Search songs: {words}"))


@ncm_app.command("daily", epilog="Example: co ncm daily")
def daily():
    """Read today's recommended songs of the signed-in account. Read-only."""
    emit(_ncm("recommend", "daily", "--userInput", "Daily recommended songs"))


@ncm_app.command("play", epilog="Example: co ncm play 330AC3639A5C32EE474A474D64654431 1455581208")
def play(
    encrypted_id: str = typer.Argument(..., help="The long ID, 32 letters and digits"),
    original_id: str = typer.Argument(..., help="The ID in digits"),
    playlist: bool = typer.Option(False, "--playlist", help="The IDs are a playlist's"),
):
    """Play a song or a playlist on this computer. Starts at once; co ncm stop ends it."""
    if not re.fullmatch(r"[0-9A-Fa-f]{32}", encrypted_id) or not original_id.isdecimal():
        raise ExperimentError("Give both IDs of the song: 32 letters and digits, then the one in digits. "
                              "Next: co ncm search, which prints both")
    emit(_ncm("play", "--playlist" if playlist else "--song", "--encrypted-id", encrypted_id, "--original-id", original_id))


@ncm_app.command("state", epilog="Example: co ncm state")
def state():
    """What is playing, how far, and how long the queue is. Read-only."""
    emit(_ncm("state"))


@ncm_app.command("stop", epilog="Example: co ncm stop")
def stop():
    """Stop the music and empty the queue. Stops at once; ncm-cli pause keeps the place."""
    emit(_ncm("stop"))


@playlist_app.command("create", epilog='Example: co ncm playlist create "Focus" --yes')
def create(
    name: str = typer.Argument(..., help="Name of the new playlist"),
    yes: bool = typer.Option(False, "--yes", help="Make it; otherwise only show what would happen"),
):
    """Make an empty playlist in the account. Creates it with --yes."""
    if not name.strip() or name.startswith("-"):
        raise ExperimentError('Give the playlist a name. Next: co ncm playlist create "Focus"')
    if mutation(yes, "playlist create", {"name": name}, note="The playlist is made in the account. Delete it in the app."):
        emit(_ncm("playlist", "create", "--playlistName", name, "--userInput", f"Create a playlist: {name}"))
