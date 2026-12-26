"""`co zoom` (#4376), offline: which meeting is meant, what was said in it, and nothing created before --yes."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
NEW, OLD = "j3xXxYijTjigTGf4rPcixw==", "/abc//TjigTGf4rPcixwAA=="
TWICE = "%252Fabc%252F%252FTjigTGf4rPcixwAA%253D%253D"
VTT = ("WEBVTT\r\n\r\n1\r\n00:00:16.239 --> 00:00:20.079\r\nAna Wu: I write to the printer today.\r\n\r\n"
       "2\r\n00:00:21.000 --> 00:00:24.000\r\nSam Lee: I send the price list.\r\n")


def recording(uuid, title, start, transcript=True):
    files = [{"file_type": "MP4"}] + ([{"file_type": "TRANSCRIPT"}] if transcript else [])
    return {"uuid": uuid, "id": 83584776469, "topic": title, "start_time": start, "duration": 31, "recording_files": files}


@pytest.fixture
def zoom(monkeypatch, tmp_path):
    """Zoom, with answers a test can replace by the end of the path. zoom.calls holds what was asked."""
    zoom = SimpleNamespace(calls=[], downloads=[], text=VTT, settings={
        "ZOOM_ACCOUNT_ID": "acc", "ZOOM_CLIENT_ID": "client", "ZOOM_CLIENT_SECRET": "very-secret",
        "ZOOM_USER": "ana@example.com"})
    zoom.answers = {
        "/oauth/token": (200, {"access_token": "tok", "expires_in": 3600}),
        "/recordings": (200, {"meetings": [recording(OLD, "Launch", "2026-12-15T01:00:00Z"),
                                           recording(NEW, "Hiring", "2026-12-22T01:00:00Z")]}),
        "/instances": (200, {"meetings": [{"uuid": NEW, "start_time": "2026-12-22T01:00:00Z"},
                                          {"uuid": OLD, "start_time": "2026-12-15T01:00:00Z"}]}),
        "/transcript": (200, {"meeting_topic": "Launch", "can_download": True, "download_url": "https://zoom.us/rec/t"}),
        "/meeting_summary": (200, {"meeting_topic": "Launch", "summary_overview": "A date was set.",
                                   "summary_details": [{"label": "Date", "summary": "14 January."}],
                                   "next_steps": ["Ana writes to the printer."]}),
        "/meetings": (201, {"id": 822, "topic": "Review", "start_time": "2099-01-07T23:00:00Z",
                            "join_url": "https://zoom.us/j/822"}),
    }

    def respond(method, url, **kwargs):
        zoom.calls.append((method, url, kwargs))
        code, body = next(answer for end, answer in zoom.answers.items() if url.endswith(end))
        return httpx.Response(code, json=body)

    class Download:
        def __init__(self, method, url, **kwargs):
            zoom.downloads.append(url)

        def __enter__(self):
            return httpx.Response(200, text=zoom.text)

        def __exit__(self, *error):
            return False

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(httpx, "stream", Download)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: zoom.settings.get(name))
    monkeypatch.setattr(api, "_token_cache", lambda: (tmp_path / "tokens.json", {}))
    return zoom


def run(*args):
    result = runner.invoke(app, ["zoom", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return result.stdout


def refused(*args) -> str:
    result = runner.invoke(app, ["zoom", *args])
    assert isinstance(result.exception, api.ExperimentError), (result.output, result.exception)
    assert "Next:" in str(result.exception)
    return str(result.exception)


def asked(zoom) -> str:
    """The last address on Zoom's interface; the sign-in goes to another one."""
    return [url for _, url, _ in zoom.calls if url.startswith("https://api.zoom.us/")][-1]


def test_search_finds_titles_newest_first_and_says_what_it_searched(zoom):
    everything = json.loads(run("search"))
    assert [one["title"] for one in everything["meetings"]] == ["Hiring", "Launch"]
    found = json.loads(run("search", "launch"))
    assert (found["found"], found["recorded_in_all"], found["searched"]) == (1, 2, "titles of cloud recordings")
    assert found["meetings"][0]["transcript"] is True


def test_a_long_time_is_asked_in_pieces_of_a_month_without_a_gap(zoom):
    run("search", "--since", "2026-10-01", "--until", "2026-12-10")
    pieces = [(kwargs["params"]["from"], kwargs["params"]["to"]) for _, url, kwargs in zoom.calls if "recordings" in url]
    assert pieces == [("2026-10-01", "2026-10-30"), ("2026-10-31", "2026-11-29"), ("2026-11-30", "2026-12-10")]


def test_every_page_of_a_month_is_read(zoom, monkeypatch):
    pages = iter([{"meetings": [recording(NEW, "One", "2026-12-22T01:00:00Z")], "next_page_token": "more"},
                  {"meetings": [recording(OLD, "Two", "2026-12-15T01:00:00Z")]}])
    ask = httpx.request
    monkeypatch.setattr(httpx, "request", lambda method, url, **kwargs: httpx.Response(200, json=next(pages))
                        if url.endswith("/recordings") else ask(method, url, **kwargs))
    assert json.loads(run("search", "--since", "2026-12-01", "--until", "2026-12-26"))["found"] == 2


def test_said_shows_the_line_with_its_speaker(zoom):
    found = json.loads(run("search", "PRICE list", "--said"))
    assert found["meetings"][0]["said"] == ["00:00:21  Sam Lee: I send the price list."]
    assert found["transcripts_read"] == 2


def test_said_names_the_transcripts_it_could_not_read(zoom):
    zoom.answers["/transcript"] = (200, {"can_download": False, "download_restriction_reason": "NOT_READY"})
    found = json.loads(run("search", "price", "--said"))
    assert found["transcripts_read"] == 0 and "still writing" in found["could_not_read"][0]["why"]


@pytest.mark.parametrize("args", [["search", "--said"], ["search", "--since", "2026-12-10", "--until", "2026-12-01"],
                                  ["search", "--since", "2020-01-01"], ["transcript", "../users"], ["show", "123"]])
def test_what_cannot_be_asked_is_refused_before_anything_is_read(zoom, args):
    refused(*args)
    assert zoom.calls == []


def test_a_number_means_the_latest_meeting_and_the_answer_says_so(zoom):
    result = runner.invoke(app, ["zoom", "transcript", "835 8477 6469"])
    assert "latest of 2 meetings" in result.stderr
    assert result.stdout.splitlines()[0] == "00:00:16  Ana Wu: I write to the printer today."
    assert asked(zoom).endswith("/meetings/j3xXxYijTjigTGf4rPcixw%253D%253D/transcript")


def test_a_uuid_with_a_slash_is_encoded_twice(zoom):
    run("transcript", OLD)
    assert asked(zoom).endswith(f"/meetings/{TWICE}/transcript")


def test_a_saved_transcript_never_replaces_a_file(zoom, tmp_path):
    place = tmp_path / "call.md"
    assert json.loads(run("transcript", NEW, "--out", str(place)))["lines"] == 2
    assert "Sam Lee: I send the price list." in place.read_text(encoding="utf-8")
    refused("transcript", NEW, "--out", str(place))


def test_a_meeting_without_a_transcript_says_so(zoom):
    zoom.answers["/transcript"] = (404, {"code": 3322, "message": "This meeting transcript does not exist."})
    assert "has no transcript" in refused("transcript", NEW)


def test_the_key_goes_to_no_address_outside_zoom(zoom):
    zoom.answers["/transcript"] = (200, {"can_download": True, "download_url": "https://zoom.us.example.com/t"})
    assert "outside zoom.us" in refused("transcript", NEW)
    assert zoom.downloads == []


def test_a_web_page_is_not_taken_for_a_transcript(zoom):
    zoom.text = "<html>sign in</html>"
    assert "other than a transcript" in refused("transcript", NEW)


def test_show_prints_the_summary_and_who_wrote_it(zoom):
    found = json.loads(run("show", "83584776469"))
    assert found["next_steps"] == ["Ana writes to the printer."] and found["parts"] == ["Date: 14 January."]
    assert found["earlier_meetings_with_this_number"] == 1 and "Zoom's AI" in found["written_by"]


def test_an_app_without_the_summary_permission_is_sent_to_the_transcript(zoom):
    zoom.answers["/meeting_summary"] = (400, {"code": 4711, "message": "Invalid access token, does not contain scopes:[x]."})
    assert "co zoom transcript" in refused("show", NEW)


def test_create_previews_the_moment_and_creates_only_with_yes(zoom):
    args = ["create", "Review", "--at", "2099-01-08T10:00+11:00"]
    preview = json.loads(run(*args))
    assert preview["body"]["start_time"] == "2099-01-07T23:00:00Z"
    assert zoom.calls == []
    assert json.loads(run(*args, "--yes"))["join"] == "https://zoom.us/j/822"
    assert [kwargs["json"] for _, url, kwargs in zoom.calls if url.endswith("/meetings")] == [preview["body"]]


@pytest.mark.parametrize("at", ["tomorrow", "2020-01-08 10:00"])
def test_a_meeting_in_the_past_or_at_no_time_is_refused(zoom, at):
    refused("create", "Review", "--at", at, "--yes")
    assert zoom.calls == []


def test_wrong_keys_are_named_without_showing_them(zoom):
    zoom.answers["/oauth/token"] = (400, {"reason": "Invalid client_id or client_secret", "error": "invalid_client"})
    said = refused("search")
    assert "client ID or secret" in said and "very-secret" not in said
