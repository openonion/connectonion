"""`co podcast` (#4401), offline: made-up feeds, transcripts in the shapes real shows publish, and sound made here."""

import hashlib
import json
import math
import wave
from array import array
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import asr_media, asr_models, environment
from connectonion.cli.commands.experiments import api, podcast, podcast_text
from connectonion.cli.main import app

runner = CliRunner()
FEED, SECRET_FEED = "https://shows.example/tea.xml", "https://paid.example/feed?token=fake-secret"
NEW, OLD_NAMESPACE = "https://podcastindex.org/namespace/1.0", "https://github.com/Podcastindex-org/podcast-namespace/blob/main/docs/1.0.md"
ITEM = """<item><title>{title}</title><guid>{title}</guid><link>https://tea.example/{title}</link><pubDate>{day}</pubDate>
<enclosure url="https://cdn.example/{title}.mp3?v=2" type="audio/mpeg"/><itunes:duration>{length}</itunes:duration>{more}</item>"""
VTT = """WEBVTT

NOTE made by hand

1
00:00:00.000 --> 00:00:04.000 align:start
<v Mei Lin>Welcome back. Today we

2
00:00:04.000 --> 00:00:08.000
<v Mei Lin>talk about tea &amp; water. How

3
00:00:08.000 --> 00:01:00.000
<v Mei Lin>hot should it be?

4
01:00:00.000 --> 01:00:05.000
<v Tom>Eighty degrees.
"""


def feed(*items, namespace=NEW, title="Tea Talk"):
    return (f'<rss xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd" xmlns:podcast="{namespace}"><channel>'
            f"<title>{title}</title>{''.join(items)}</channel></rss>").encode()


def item(title, day="Tue, 22 Dec 2026 10:00:00 +0000", length="1:02:03", more=""):
    return ITEM.format(title=title, day=day, length=length, more=more)


def tagged(url, kind):
    return f'<podcast:transcript url="{url}" type="{kind}"/>'


@pytest.fixture
def web(monkeypatch, tmp_path):
    """The internet, as {address: body or status}; web.asked holds each address that was read."""
    web = SimpleNamespace(pages={}, asked=[], settings={}, inside={}, folder=tmp_path / "podcast")

    def stream(method, url, follow_redirects, **kwargs):
        assert not follow_redirects  # each address on the way is checked first
        web.asked.append(url)
        answer = web.pages[url]
        if isinstance(answer, Exception):
            raise answer
        body = {"status_code": answer} if isinstance(answer, int) else {"status_code": 200, "content": answer}
        if isinstance(answer, str):
            body = {"status_code": 302, "headers": {"location": answer}}

        class Opened:
            def __enter__(self):
                return httpx.Response(**body)

            def __exit__(self, *error):
                return False

        return Opened()

    monkeypatch.setattr(httpx, "stream", stream)
    monkeypatch.setattr(podcast.socket, "getaddrinfo", lambda host, port: [(0, 0, 0, "", (web.inside.get(host, "8.8.8.8"), 0))])
    monkeypatch.setattr(environment, "global_config_dir", lambda: tmp_path)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: web.settings.get(name))
    return web


def run(*args):
    result = runner.invoke(app, ["podcast", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return result.stdout


def said(*args):
    return json.loads(run(*args))


def failure(*args):
    error = runner.invoke(app, ["podcast", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def one_episode(web, *transcripts):
    """Follow a show with one episode and return the episode's id."""
    web.pages[FEED] = feed(item("one", more="".join(transcripts)))
    run("follow", FEED)
    return said("new", "--since", "2026-12-01")["episodes"][0]["id"]


def test_new_lists_the_episodes_since_a_day_newest_first(web):
    web.pages[FEED] = feed(item("old", "Tue, 01 Dec 2026 10:00:00 +0000"), item("late", "Thu, 24 Dec 2026 23:00:00 -0500", "184"),
                           item("early", more=tagged("https://tea.example/e.vtt", "text/vtt")))
    assert said("follow", FEED)["followed"] == "Tea Talk"
    late, early = said("new", "--since", "2026-12-20")["episodes"]
    assert (late["title"], late["published"], late["minutes"], late["transcript"]) == ("late", "2026-12-25T04:00:00+00:00", 3, "none")
    assert (early["title"], early["minutes"], early["transcript"]) == ("early", 62, "published")
    assert said("new", "--since", "2026-12-20", "-n", "1")["more"] == 1


def test_an_item_without_a_sound_file_or_a_date_does_not_stop_the_list(web):
    web.pages[FEED] = feed("<item><title>a note</title></item>", item("undated", "soon"), item("one"))
    run("follow", FEED)
    assert [one["title"] for one in said("new", "--since", "2026-12-01")["episodes"]] == ["one"]


def test_one_broken_show_does_not_hide_the_others(web):
    other = "https://shows.example/coffee.xml"
    web.pages.update({FEED: feed(item("one")), other: feed(item("two"), title="Coffee Talk")})
    run("follow", FEED), run("follow", other)
    web.pages[other] = 500
    answer = said("new", "--since", "2026-12-01")
    assert [one["title"] for one in answer["episodes"]] == ["one"]
    assert "HTTP 500" in answer["failed"]["Coffee Talk"]


@pytest.mark.parametrize("answer", [403, httpx.ConnectError(f"no route to {SECRET_FEED}"), b"<html><body>Hello"])
def test_a_private_feed_address_never_shows_in_an_error(web, answer):
    web.pages[SECRET_FEED] = answer
    problem = failure("follow", SECRET_FEED)
    assert "Next:" in problem and "fake-secret" not in problem


@pytest.mark.parametrize("address", ["127.0.0.1", "192.168.1.1", "169.254.169.254", "::1", "::ffff:10.0.0.1"])
def test_a_feed_cannot_make_this_computer_call_an_address_at_home(web, address):
    web.inside["router.example"] = address
    inside = "http://router.example/reboot"
    episode = one_episode(web, tagged(inside, "text/vtt"))
    assert "inside your own network" in failure("transcript", episode)
    web.pages[FEED] = feed(item("one", more=tagged("https://tea.example/one.vtt", "text/vtt")))
    run("new", "--since", "2026-12-01")
    web.pages["https://tea.example/one.vtt"] = inside
    assert "inside your own network" in failure("transcript", episode)
    assert web.asked.count(inside) == 0


def test_a_show_served_at_home_and_a_proxy_that_answers_for_every_name_both_work(web):
    web.inside.update({"shows.example": "192.168.1.5", "tea.example": "198.18.0.7"})
    episode = one_episode(web, tagged("https://tea.example/one.vtt", "text/vtt"))
    web.pages["https://tea.example/one.vtt"] = "/moved.vtt"
    web.pages["https://tea.example/moved.vtt"] = VTT.encode()
    assert "2 passages" in run("transcript", episode)


def test_a_sound_file_without_end_is_stopped_and_not_kept(studio, monkeypatch, tmp_path):
    monkeypatch.setattr(podcast, "LARGEST_SOUND", 5)
    assert "not kept" in failure("cut", one_episode(studio), "--from", "0:17", "--to", "0:52", "--out", str(tmp_path / "a.mp3"))
    assert [path.name for path in studio.folder.iterdir()] == ["state.json"]


def test_an_item_with_impossible_numbers_does_not_hide_the_others(web):
    web.pages[FEED] = feed(item("far", "Fri, 31 Dec 9999 23:59:00 -1200"), item("long", length="9" * 400), item("one"))
    run("follow", FEED)
    assert {one["title"] for one in said("new", "--since", "2026-12-01")["episodes"]} == {"long", "one"}


def test_a_transcript_that_cannot_be_read_offers_to_make_one(web):
    episode = one_episode(web, tagged("https://tea.example/one.json", "application/json"))
    for broken in (b'{"segments": [', b'{"segments": [{"text": "x"}]}', b'{}'):
        web.pages["https://tea.example/one.json"] = broken
        assert "--make" in failure("transcript", episode)


def test_a_name_is_looked_up_with_a_signed_request_and_several_matches_change_nothing(web, monkeypatch):
    web.settings.update(PODCASTINDEX_KEY="UXKC", PODCASTINDEX_SECRET="fake-secret")
    monkeypatch.setattr(podcast.time, "time", lambda: 1613713388.9)
    shows = [{"title": "Tea Talk", "author": "Mei", "url": FEED}, {"title": "Tea Talk Extra", "url": "https://x.example/f"}]

    def search(method, url, headers, params, **kwargs):
        assert headers["X-Auth-Date"] == "1613713388"
        assert headers["Authorization"] == hashlib.sha1(b"UXKCfake-secret1613713388").hexdigest()
        return httpx.Response(200, json={"feeds": shows})

    monkeypatch.setattr(httpx, "request", search)
    answer = said("follow", "tea")
    assert answer["followed"] is None and answer["shows"][0]["feed"] == FEED
    assert not web.asked and not podcast._state()["shows"]
    web.pages[FEED] = feed(item("one"))
    assert said("follow", "tea talk")["followed"] == "Tea Talk"


def test_a_transcript_is_read_once_and_keeps_names_and_times(web):
    address = "https://tea.example/one.vtt"
    episode = one_episode(web, tagged("https://tea.example/one.html", "text/html"),
                          tagged("https://tea.example/one.srt", "application/srt"), tagged(address, "text/vtt"))
    web.pages[address] = VTT.encode()
    lines = run("transcript", episode).splitlines()
    assert lines[1] == "2 passages."
    assert lines[2] == "[0:00] Mei Lin: Welcome back. Today we talk about tea & water. How hot should it be?"
    assert lines[3] == "[1:00:00] Tom: Eighty degrees."
    assert run("transcript", episode, "--from", "1:00:00").splitlines()[2:] == lines[3:]
    assert run("transcript", episode, "--search", "TEA hot").splitlines()[2:] == lines[2:3]
    assert web.asked.count(address) == 1


def test_a_transcript_tag_under_the_old_namespace_address_is_found(web):
    web.pages[FEED] = feed(item("one", more=tagged("https://tea.example/one.srt", "application/srt")), namespace=OLD_NAMESPACE)
    run("follow", FEED)
    assert said("new", "--since", "2026-12-01")["episodes"][0]["transcript"] == "published"


def test_nobody_is_quoted_when_the_transcript_names_nobody(web):
    episode = one_episode(web, tagged("https://tea.example/one.srt", "application/x-subrip"))
    web.pages["https://tea.example/one.srt"] = "1\r\n00:00:01,000 --> 00:00:02,500\r\nJust pour it.\r\n".encode()
    assert "do not say who said what" in run("transcript", episode)


def test_json_transcripts_are_read():
    text = json.dumps({"version": "1.0.0", "segments": [{"speaker": "Jordan", "startTime": 0.2, "endTime": 2.2, "body": "Hello"},
                                                        {"startTime": 2.2, "body": "there."}]})
    first, second = podcast_text.read_cues(text)
    assert (first["who"], first["start"], first["end"], second["who"], second["text"]) == ("Jordan", 0.2, 2.2, "", "there.")


def test_a_sentence_that_starts_inside_a_caption_gets_a_time_inside_it():
    spoken = podcast_text.sentences(podcast_text.read_cues(VTT))
    assert [one["text"] for one in spoken] == ["Welcome back.", "Today we talk about tea & water.", "How hot should it be?",
                                               "Eighty degrees."]
    assert 0 < spoken[1]["start"] < 4 and 4 < spoken[2]["start"] < 8


def test_speech_without_full_stops_is_still_cut_into_passages():
    cues = [{"start": at * 5.0, "end": at * 5.0 + 5, "who": "", "text": "然后我们继续"} for at in range(60)]
    assert 5 <= len(podcast_text.passages(podcast_text.sentences(cues))) <= 12


def test_no_transcript_says_how_to_make_one_and_names_the_model_to_install_before_loading_sound(web):
    episode = one_episode(web)
    assert f"co podcast transcript {episode} --make moonshine-tiny-en" in failure("transcript", episode)
    assert "co asr install moonshine-tiny-en" in failure("transcript", episode, "--make", "moonshine-tiny-en")
    assert "co asr models" in failure("transcript", episode, "--make", "best")
    assert web.asked == [FEED, FEED]


@pytest.fixture
def studio(web, monkeypatch):
    """An episode of 100 seconds: a tone with a one-second pause after every 9 seconds, without FFmpeg."""
    def export(source, target, start, end):
        rate = 16000
        moments = (at / rate for at in range(int(start * rate), int(min(end, 100) * rate)))
        sound = array("h", (0 if moment % 10 >= 9 else int(9000 * math.sin(moment * 2764)) for moment in moments))
        with wave.open(str(target), "wb") as file:
            file.setparams((1, 2, rate, 0, "NONE", ""))
            file.writeframes(sound.tobytes())

    def ffmpeg(arguments, timeout):
        web.command = arguments
        Path(arguments[-1]).write_bytes(b"sound")

    monkeypatch.setattr(asr_media, "export_window", export)
    monkeypatch.setattr(asr_media, "probe_duration", lambda path: 100.0)
    monkeypatch.setattr(asr_media, "_tool", lambda name: name)
    monkeypatch.setattr(asr_media, "_run", ffmpeg)
    web.pages["https://cdn.example/one.mp3?v=2"] = b"whole episode"
    return web


def test_a_cut_moves_both_ends_into_the_pauses(studio, tmp_path):
    episode = one_episode(studio)
    answer = said("cut", episode, "--from", "0:17", "--to", "0:52", "--out", str(tmp_path / "walk.mp3"))
    assert (answer["from"], answer["to"], answer["link"]) == ("0:19", "0:49", "https://tea.example/one")
    begin, length = (float(studio.command[studio.command.index(option) + 1]) for option in ("-ss", "-t"))
    assert 19 < begin < 20 and 49 < begin + length < 50
    run("cut", episode, "--from", "0:30", "--to", "0:52", "--out", str(tmp_path / "again.mp3"))
    assert studio.asked.count("https://cdn.example/one.mp3?v=2") == 1


def test_a_cut_takes_the_whole_sentence_that_the_transcript_shows(studio, tmp_path):
    episode = one_episode(studio, tagged("https://tea.example/one.srt", "application/srt"))
    studio.pages["https://tea.example/one.srt"] = (b"00:00:09,900 --> 00:00:29,200\nA long story.\n\n"
                                                   b"00:00:29,900 --> 00:00:49,000\nAnd its end.\n")
    answer = said("cut", episode, "--from", "0:22", "--to", "0:31", "--out", str(tmp_path / "story.mp3"))
    assert (answer["from"], answer["to"]) == ("0:09", "0:49")


def test_a_cut_says_when_the_sound_is_not_as_long_as_the_show_says(studio, tmp_path):
    assert "Advertisements" in said("cut", one_episode(studio), "--from", "0:17", "--to", "0:52", "--out", str(tmp_path / "a.mp3"))["note"]


@pytest.mark.parametrize("start,end,name,problem", [
    ("soon", "0:52", "a.mp3", "soon is not a time"), ("0:52", "0:17", "a.mp3", "1:40 long"), ("0:17", "9:00", "a.mp3", "1:40 long"),
    ("0:17", "0:52", "a.txt", "--out must be"), ("0:17", "0:52", "there.mp3", "--out must be")])
def test_an_impossible_cut_is_refused_and_writes_nothing(studio, tmp_path, start, end, name, problem):
    (tmp_path / "there.mp3").write_bytes(b"mine")
    assert problem in failure("cut", one_episode(studio), "--from", start, "--to", end, "--out", str(tmp_path / name))
    assert (tmp_path / "there.mp3").read_bytes() == b"mine" and not (tmp_path / "a.mp3").exists()


def test_unfollow_deletes_what_was_kept_for_the_show(studio, tmp_path):
    episode = one_episode(studio)
    run("cut", episode, "--from", "0:17", "--to", "0:52", "--out", str(tmp_path / "walk.mp3"))
    assert list(studio.folder.glob(f"{episode}*"))
    run("unfollow", "tea talk")
    assert not list(studio.folder.glob(f"{episode}*")) and (tmp_path / "walk.mp3").exists()
    assert "co podcast new" in failure("transcript", episode)
    assert "no show yet" in failure("unfollow", "tea talk")
