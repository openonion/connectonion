"""co podcast (#4401): follow shows by their open feeds, read a transcript with times, and cut out the part that matters.

It keeps state.json (shows and episodes) in co's global folder under podcast/, and next to it the audio and transcript
of each episode that was opened, so that an episode is loaded once.
"""

import hashlib
import ipaddress
import json
import os
import re
import socket
import sys
import tempfile
import time
import xml.etree.ElementTree as ElementTree
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Optional
from urllib.parse import urljoin, urlparse

import httpx
import typer

from .api import ExperimentError, emit, group, key, request
from .podcast_text import between_sentences, line, make_cues, media, need_model, passages, read_cues, sentences

podcast_app = group(
    "podcast",
    "Podcasts: new episodes of the shows you follow, transcripts with times, and one part cut out.",
    "none for a show whose feed address you know. To find a show by name, get a free key at api.podcastindex.org and "
    "save it with co env set PODCASTINDEX_KEY and PODCASTINDEX_SECRET. cut and transcript --make need FFmpeg",
    "new --since monday",
    writes="Changes only files on this computer. Loading an episode counts as one listener for the show. A cut is for "
           "the user's own listening, and a summary should name the show and link the episode.",
)

SEARCH = "https://api.podcastindex.org/api/1.0/search/byterm"
AGENT = "co-podcast (+https://github.com/openonion/connectonion)"
DAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
KINDS = (".mp3", ".m4a", ".ogg", ".flac", ".wav")
FORMATS = ("vtt", "json", "srt", "subrip")  # those with times, the one most likely to name speakers first
LARGEST_TEXT, LARGEST_SOUND = 100_000_000, 2_000_000_000  # bytes: a feed can name a stream that never ends
# Proxy apps such as Clash and sing-box answer every name with one of these. They lead outside.
FAKE = [ipaddress.ip_network("198.18.0.0/15"), ipaddress.ip_network("fc00::/18")]
EPISODE = typer.Argument(..., help="The episode's id, from co podcast new")


def _folder() -> Path:
    from ....environment import global_config_dir

    folder = global_config_dir() / "podcast"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder


def _kept(name: str, otherwise):
    path = _folder() / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else otherwise


def _state() -> dict:
    return _kept("state.json", {"shows": {}, "episodes": {}})


def _save(name: str, data) -> None:
    with tempfile.NamedTemporaryFile("w", dir=_folder(), delete=False, encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False)
    os.replace(file.name, _folder() / name)


def _keep_out(url: str, home: str) -> None:
    """A feed is written by a stranger. It may not make this computer call a router or a program at home, unless the
    feed itself is served from there."""
    host = urlparse(url).hostname or ""
    if host == home:
        return
    try:
        found = [ipaddress.ip_address(one[4][0].split("%")[0]) for one in socket.getaddrinfo(host, None)]
    except socket.gaierror:
        return  # the request itself says what is wrong, or a proxy knows the name
    for one in (getattr(ip, "ipv4_mapped", None) or ip for ip in found):
        if not one.is_global and not any(one in fake for fake in FAKE):
            raise ExperimentError("The feed points to an address inside your own network, so it was not opened. "
                                  "Next: check that you trust this show")


def _load(url: str, what: str, home: str, to: Path = None) -> bytes:
    """One GET. home is the host that the user named. A private feed's address is a secret, so no error shows it."""
    try:
        for _ in range(10):  # podcast addresses go through several counting services
            _keep_out(url, home)
            with httpx.stream("GET", url, follow_redirects=False, timeout=60, headers={"User-Agent": AGENT}) as answer:
                if answer.has_redirect_location:
                    url = urljoin(url, answer.headers["location"])
                    continue
                if not answer.is_success:
                    paid = " It may be for paying listeners only." if answer.status_code in (401, 402, 403) else ""
                    raise ExperimentError(f"{what} answered HTTP {answer.status_code}.{paid} Next: check on the show's "
                                          "own page that it is still there")
                return _received(answer, what, to)
    except ExperimentError:
        raise
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as error:
        raise ExperimentError(f"{what} could not be loaded ({type(error).__name__}). Next: check the address and the "
                              "internet connection, then run it again") from None
    raise ExperimentError(f"{what} sends from one address to the next without end. Next: check the show's own page")


def _received(answer, what: str, to: Optional[Path]) -> bytes:
    """The body, or nothing when it went into the file to."""
    kept, size, part = [], 0, to.with_suffix(".part").open("wb") if to else None
    try:
        for block in answer.iter_bytes(1 << 20):
            size += len(block)
            if size > (LARGEST_SOUND if to else LARGEST_TEXT):
                raise ExperimentError(f"{what} is larger than {size // 1_000_000} MB, so it was not kept. Next: check on "
                                      "the show's own page what it is")
            part.write(block) if part else kept.append(block)
    except BaseException:
        if part:
            part.close()
            Path(part.name).unlink()
        raise
    if part:
        part.close()
        os.replace(part.name, to)
    return b"".join(kept)


def _tags(item, name: str) -> list:
    """Children by short name: feeds have used more than one namespace address for podcast:transcript."""
    return [one for one in item if one.tag.rpartition("}")[2] == name]


def _text(item, name: str) -> str:
    return next((line(one.text) for one in _tags(item, name) if line(one.text)), "")


def _seconds(clock: Optional[str]) -> Optional[float]:
    """3725, 62:05 or 1:02:05."""
    if not re.fullmatch(r"\d{1,6}|(\d{1,3}:)?\d{1,3}:\d\d", clock or ""):
        return None
    return sum(int(part) * 60 ** place for place, part in enumerate(reversed(clock.split(":"))))


def _clock(seconds: float) -> str:
    minutes, rest = divmod(int(seconds), 60)
    return f"{minutes // 60}:{minutes % 60:02}:{rest:02}" if minutes >= 60 else f"{minutes}:{rest:02}"


def _published(item) -> str:
    try:
        when = parsedate_to_datetime(_text(item, "pubDate"))
        return (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()
    except (ValueError, OverflowError):
        return datetime.fromtimestamp(0, timezone.utc).isoformat()


def _read_feed(url: str) -> tuple:
    """(show title, episodes by id) of one feed. An item without a sound file is not an episode."""
    try:
        channel = ElementTree.fromstring(_load(url, "The feed", urlparse(url).hostname)).find("channel")
    except ElementTree.ParseError:
        channel = None
    if channel is None:
        raise ExperimentError("That address is not a podcast feed. Next: find the RSS link on the show's site, or co "
                              "podcast follow <the show's name>")
    show, episodes = _text(channel, "title"), {}
    for item in _tags(channel, "item"):
        sound = next((one.get("url") for one in _tags(item, "enclosure") if one.get("url")), None)
        timed = [(rank, one.get("url")) for one in _tags(item, "transcript") for rank, kind in enumerate(FORMATS)
                 if one.get("url") and kind in one.get("type", "").lower()]
        if sound:
            identifier = hashlib.sha256(f"{url} {_text(item, 'guid') or sound}".encode()).hexdigest()[:8]
            episodes[identifier] = {
                "show": show, "title": _text(item, "title"), "published": _published(item), "feed": url, "sound": sound,
                "link": _text(item, "link") or None, "seconds": _seconds(_text(item, "duration")),
                "transcript": min(timed)[1] if timed else None}
    return show, episodes


def _search(name: str) -> list:
    public, secret, now = key("PODCASTINDEX_KEY"), key("PODCASTINDEX_SECRET"), str(int(time.time()))
    signed = hashlib.sha1((public + secret + now).encode()).hexdigest()  # how Podcast Index documents its sign-in
    headers = {"User-Agent": AGENT, "X-Auth-Key": public, "X-Auth-Date": now, "Authorization": signed}
    found = request(SEARCH, params={"q": name, "max": 10}, headers=headers).get("feeds") or []
    return [{"title": one["title"], "by": one.get("author"), "feed": one["url"]} for one in found]


@podcast_app.command("follow", epilog='Example: co podcast follow https://podnews.net/rss  |  co podcast follow "Latent Space"')
def follow(show: str = typer.Argument(..., help="The feed's address, or the show's name (needs a free Podcast Index key)")):
    """Follow a show. Changes only the list on this computer that co podcast new reads. A name that fits several shows changes nothing and prints them with their feeds."""
    if "://" not in show:
        found = _search(show)
        same = [one for one in found if one["title"].casefold() == show.casefold()] or found
        if len(same) != 1:
            return emit({"followed": None, "shows": found, "next": "co podcast follow <feed> with the feed of the right one"})
        show = same[0]["feed"]
    title, episodes = _read_feed(show)
    state = _state()
    state["shows"][show] = title
    _save("state.json", state)
    emit({"followed": title, "episodes_in_feed": len(episodes), "next": "co podcast new"})


@podcast_app.command("unfollow", epilog='Example: co podcast unfollow "Podnews Daily"')
def unfollow(show: str = typer.Argument(..., help="The show's title, as co podcast new prints it")):
    """Take a show off the list. Deletes the audio and transcripts kept here for it. Your cuts stay."""
    state = _state()
    feed = next((feed for feed, title in state["shows"].items() if title.casefold() == show.casefold()), None)
    if not feed:
        raise ExperimentError(f"You do not follow {show}. You follow: {', '.join(state['shows'].values()) or 'no show yet'}")
    for name in [name for name, one in state["episodes"].items() if one["feed"] == feed]:
        del state["episodes"][name]
        for file in _folder().glob(f"{name}.*"):
            file.unlink()
    del state["shows"][feed]
    _save("state.json", state)
    emit({"unfollowed": show})


def _since(value: str) -> str:
    from ..mail_window import parse_since

    if value.lower() in DAYS:
        today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        start = (today - timedelta(days=(today.weekday() - DAYS.index(value.lower())) % 7)).astimezone(timezone.utc)
        return start.isoformat()
    try:
        return parse_since(value).astimezone(timezone.utc).isoformat()
    except ValueError as error:
        raise ExperimentError(f"--since: {error} A weekday works too, such as monday.") from None


@podcast_app.command("new", epilog="Example: co podcast new --since monday  |  co podcast new --since 2026-12-01 -n 50")
def new(since: str = typer.Option("7d", "--since", help="monday, 7d, 2w or 2026-12-01"),
        limit: int = typer.Option(20, "--limit", "-n", min=1, max=200, help="How many episodes, newest first")):
    """List recent episodes of the shows you follow, newest first, with the id that transcript and cut take. Read-only."""
    start, state, found, failed = _since(since), _state(), {}, {}
    if not state["shows"]:
        raise ExperimentError("You follow no show yet. Next: co podcast follow <feed address or name>")
    for feed, title in state["shows"].items():
        try:
            found.update(_read_feed(feed)[1])
        except ExperimentError as error:  # one broken show must not hide the others
            failed[title] = str(error)
    recent = sorted((name for name in found if found[name]["published"] >= start), key=lambda name: found[name]["published"],
                    reverse=True)
    state["episodes"].update({name: found[name] for name in recent[:limit]})
    _save("state.json", state)
    shown = [{"id": name, **{field: found[name][field] for field in ("show", "title", "published", "link")},
              "minutes": round((found[name]["seconds"] or 0) / 60) or None,
              "transcript": "published" if found[name]["transcript"] else "none"} for name in recent[:limit]]
    emit({"episodes": shown, "more": len(recent) - len(shown), **({"failed": failed} if failed else {})})


def _episode(name: str) -> dict:
    found = _state()["episodes"].get(name)
    if not found:
        raise ExperimentError(f"No episode {name} is known here. Next: co podcast new --since 30d")
    return found


def _audio(name: str, episode: dict) -> Path:
    kind = Path(urlparse(episode["sound"]).path).suffix.lower()
    path = _folder() / f"{name}{kind if kind in KINDS else '.mp3'}"
    if not path.exists():
        print("Loading the whole episode, once.", file=sys.stderr)
        _load(episode["sound"], "The sound file", urlparse(episode["feed"]).hostname, to=path)
    return path


def _cues(name: str, episode: dict, model: str = None) -> list:
    """The transcript kept here, else the published one, else one made here when a model is given, else nothing."""
    cues = _kept(f"{name}.json", [])
    if not cues and episode["transcript"]:
        text = _load(episode["transcript"], "The transcript", urlparse(episode["feed"]).hostname)
        cues = read_cues(text.decode("utf-8", "replace"))
    if not cues and model:
        need_model(model)
        cues = make_cues(_audio(name, episode), model)
    if cues:
        _save(f"{name}.json", cues)
    return cues


def _moment(clock: Optional[str], otherwise: float = None) -> float:
    if clock and _seconds(clock) is None:
        raise ExperimentError(f"{clock} is not a time. Write 12:40 or 1:02:40.")
    return _seconds(clock) if clock else otherwise


@podcast_app.command("transcript", epilog='Example: co podcast transcript 3fa21c07 --search "code review"')
def transcript(
    episode: str = EPISODE,
    search: str = typer.Option("", "--search", "-s", help="Only passages that hold all of these words"),
    start: Optional[str] = typer.Option(None, "--from", help="Begin at this time, such as 12:40"),
    end: Optional[str] = typer.Option(None, "--to", help="Stop at this time, such as 22:10"),
    make: Optional[str] = typer.Option(None, "--make", help="If the show publishes none, make it on this computer with this "
                                       "model from co asr models. Free, takes minutes, uploads nothing"),
):
    """Print an episode as passages of about half a minute, each with its time. An hour is about 12,000 words, so narrow it with --search, or --from and --to.

    Writes nothing but a copy of the transcript that the show publishes, kept here for next time.
    """
    one, first, last = _episode(episode), _moment(start, 0), _moment(end, float("inf"))
    cues = _cues(episode, one, make)
    if not cues:
        raise ExperimentError(f"The show publishes no transcript with times. Next: co podcast transcript {episode} --make "
                              "moonshine-tiny-en (English), or --make paraformer (Chinese and English)")
    found = [part for part in passages(sentences(cues)) if part["end"] > first and part["start"] < last
             and all(word in part["text"].casefold() for word in search.casefold().split())]
    who = "" if any(cue["who"] for cue in cues) else " No speaker is named, so do not say who said what."
    made = "" if not cues[0].get("made") else " A model on this computer made it, so check names and quotes against the sound."
    print(f"{one['show']} | {one['title']} | {one['link'] or 'no link'}\n{len(found)} passages.{who}{made}")
    for part in found:
        print(f"[{_clock(part['start'])}] {part['who'] + ': ' if part['who'] else ''}{part['text']}")


@podcast_app.command("cut", epilog="Example: co podcast cut 3fa21c07 --from 12:40 --to 22:10 --out walk.mp3")
def cut(
    episode: str = EPISODE,
    start: str = typer.Option(..., "--from", help="Where the part begins, such as 12:40"),
    end: str = typer.Option(..., "--to", help="Where it ends, such as 22:10"),
    out: Path = typer.Option(..., "--out", "-o", help=f"New sound file: {', '.join(KINDS)}"),
):
    """Cut one part out of an episode, for the user's own listening. Creates one sound file. Both ends move to a pause between sentences.

    Loads the whole episode the first time, often 50 to 150 MB, and keeps it here.
    """
    from ....asr_media import _run, _tool, probe_duration

    one, first, last, path = _episode(episode), _moment(start), _moment(end), out.expanduser().absolute()
    if path.suffix.lower() not in KINDS or path.exists() or not path.parent.is_dir():
        raise ExperimentError(f"--out must be a new file in a folder that exists, ending in {', '.join(KINDS)}: {path}")
    ffmpeg, cues, audio = media(_tool, "ffmpeg"), _cues(episode, one), _audio(episode, one)
    length = media(probe_duration, audio)
    if not first < last <= length + 1:
        raise ExperimentError(f"--from must come before --to, and the episode is {_clock(length)} long.")
    begin, stop = between_sentences(audio, cues, first, last)
    media(_run, [ffmpeg, "-v", "error", "-protocol_whitelist", "file,pipe", "-ss", f"{begin:.2f}", "-i", str(audio), "-t",
                 f"{stop - begin:.2f}", "-map", "0:a:0", "-map_metadata", "-1", "-metadata", f"title={one['title']}", str(path)], 600)
    note = (f"The sound is {_clock(length)} long but the show says {_clock(one['seconds'])}. Advertisements move the "
            "transcript's times, so check where the cut begins.") if abs((one["seconds"] or length) - length) > 5 else None
    emit({"file": str(path), "from": _clock(begin), "to": _clock(stop), **{field: one[field] for field in
          ("show", "title", "link")}, **({"note": note} if note else {})})
