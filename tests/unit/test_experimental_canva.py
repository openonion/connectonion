"""co canva: a sign-in that renews itself, and designs that are found, made and saved."""

import json
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment, secret_store
from connectonion.cli.commands.experiments import canva
from connectonion.cli.main import app

FILES = "https://files.example.com/"
DESIGN = {"id": "DAone", "title": "Launch poster", "page_count": 1, "created_at": 1, "updated_at": 2,
          "urls": {"edit_url": "https://www.canva.com/edit/one", "view_url": "https://www.canva.com/view/one"}}


class Canva:
    """Canva with one valid refresh token at a time. .jobs says how each job answers when somebody looks."""

    def __init__(self):
        self.refresh, self.access, self.renewed, self.asked = "r0", set(), 0, []
        self.jobs = [{"status": "success", "urls": [FILES + "1"], "result": {"design": DESIGN}}]
        self.more = None

    def answer(self, method, url, **kwargs):
        path = url.removeprefix("https://api.canva.com")
        self.asked.append((method, path, kwargs))
        if path == "/auth/v1/oauth/token":
            return self.token(kwargs["data"])
        if kwargs["headers"]["Authorization"].removeprefix("Bearer ") not in self.access:
            return httpx.Response(401, json={"code": "invalid_access_token", "message": "Access token is invalid"})
        if path == "/rest/v1/designs":
            return httpx.Response(200, json={"items": [DESIGN], "continuation": self.more})
        if method == "POST":
            return httpx.Response(200, json={"job": {"id": "job1", "status": "in_progress"}})
        return httpx.Response(200, json={"job": {"id": "job1", **(self.jobs.pop(0) if self.jobs[1:] else self.jobs[0])}})

    def token(self, form):
        if form["grant_type"] == "refresh_token" and form["refresh_token"] != self.refresh:
            return httpx.Response(400, json={"code": "invalid_grant", "message": "Invalid refresh token"})
        self.renewed += 1
        self.refresh = f"r{self.renewed}"
        self.access = {f"access-{self.renewed}"}
        return httpx.Response(200, json={"access_token": f"access-{self.renewed}", "refresh_token": self.refresh,
                                         "expires_in": 14400})


@pytest.fixture
def fake(monkeypatch, tmp_path):
    canva_server, saved = Canva(), {"CANVA_CLIENT_ID": "OC-id", "CANVA_CLIENT_SECRET": "cnvca-secret",
                                    "CANVA_REFRESH_TOKEN": "r0"}
    canva_server.saved = saved
    files = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, content=b"picture")))
    monkeypatch.setattr(httpx, "request", canva_server.answer)
    monkeypatch.setattr(httpx, "stream", files.stream)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", saved.get)
    monkeypatch.setattr(environment, "global_config_dir", lambda: tmp_path / "co")
    monkeypatch.setattr(secret_store, "put", lambda folder, name, value: saved.update({name: value}))
    monkeypatch.setattr(canva.time, "sleep", lambda seconds: None)
    monkeypatch.chdir(tmp_path)
    return canva_server


def run(*args):
    result = CliRunner().invoke(app, ["canva", *args])
    result.said = f"{result.output} {result.exception}"
    assert "cnvca-secret" not in result.said and "access-" not in result.said
    return result


def sent(fake, path):
    return [kwargs["json"] for method, asked, kwargs in fake.asked if method == "POST" and asked == path]


def test_connect_prints_a_link_and_finishes_with_the_address_that_comes_back(fake):
    link = next(line for line in run("connect").output.splitlines() if line.startswith("https://"))
    asked = {name: values[0] for name, values in parse_qs(urlparse(link).query).items()}
    assert asked["code_challenge_method"] == "S256" and "design:content:write" in asked["scope"]
    assert fake.asked == []
    result = run("connect", f"{asked['redirect_uri']}?code=abc&state={asked['state']}")
    assert result.exit_code == 0, result.said
    form = fake.asked[0][2]["data"]
    assert form["code"] == "abc" and 43 <= len(form["code_verifier"]) <= 128
    assert fake.saved["CANVA_REFRESH_TOKEN"] == "r1"


@pytest.mark.parametrize("address", ["https://example.com/?code=abc&state=other", "abc",
                                     "http://127.0.0.1:3001/oauth/redirect?error=access_denied&state=s"])
def test_an_address_from_another_sign_in_is_refused_before_anything_is_sent(address, fake):
    run("connect")
    result = run("connect", address)
    assert result.exit_code == 1 and "Next: co canva connect" in result.said
    assert fake.asked == []


def test_each_refresh_token_is_used_once_and_the_next_one_is_kept(fake):
    assert run("search").exit_code == 0
    fake.access.clear()  # four hours later
    assert run("search").exit_code == 0
    assert fake.renewed == 2 and fake.saved["CANVA_REFRESH_TOKEN"] == "r2"


def test_a_sign_in_that_has_ended_says_to_connect_again(fake):
    fake.refresh = "used by something else"
    result = run("search")
    assert result.exit_code == 1 and "Next: co canva connect" in result.said


def test_not_connected_says_so(fake):
    fake.saved.pop("CANVA_REFRESH_TOKEN")
    assert "Next: co canva connect" in run("search").said


def test_search_shows_that_there_are_more(fake):
    fake.more = "page2"
    answer = json.loads(run("search", "launch poster", "--limit", "1").stdout.splitlines()[0])
    assert answer == {"designs": [{"id": "DAone", "title": "Launch poster", "pages": 1,
                                   "edit": "https://www.canva.com/edit/one"}], "next": "page2"}
    assert fake.asked[-1][2]["params"] == {"query": "launch poster", "limit": 1}


def test_create_previews_and_names_the_cost_without_signing_in(fake):
    result = run("create", "Five slides")
    assert result.exit_code == 0 and "AI credits" in result.output
    assert fake.asked == []


def test_create_waits_for_the_design(fake):
    fake.jobs.insert(0, {"status": "in_progress"})
    result = run("create", "One page", "--type", "doc", "--yes")
    assert json.loads(result.stdout.splitlines()[0])["id"] == "DAone"
    assert sent(fake, "/rest/v1/generations") == [{"brief": "One page", "design_type": {"type": "preset", "name": "doc"}}]


def test_a_slow_create_is_started_once_and_says_to_look_first(fake, monkeypatch):
    fake.jobs = [{"status": "in_progress"}]
    clock = iter(range(0, 1000, 8))
    monkeypatch.setattr(canva.time, "monotonic", lambda: next(clock))
    result = run("create", "Slides", "--wait", "10", "--yes")
    assert result.exit_code == 1 and "Next: co canva search" in result.said
    assert len(sent(fake, "/rest/v1/generations")) == 1


@pytest.mark.parametrize("args", [["create", " ", "--yes"], ["create", "x" * 5001, "--yes"],
                                  ["create", "Poster", "--type", "poster", "--yes"],
                                  ["export", "DAone", "--output", "poster"], ["export", "DAone", "--output", "a.svg"]])
def test_what_canva_cannot_do_is_refused_before_anything_is_sent(args, fake):
    assert run(*args).exit_code != 0
    assert fake.asked == []


def test_export_saves_one_file_under_the_name_given(fake, tmp_path):
    result = run("export", "DAone", "--output", "out/poster.jpeg")
    assert result.exit_code == 0, result.said
    assert (tmp_path / "out" / "poster.jpeg").read_bytes() == b"picture"
    assert sent(fake, "/rest/v1/exports") == [{"design_id": "DAone", "format": {"type": "jpg"}}]


def test_a_design_with_more_pages_becomes_numbered_files_and_replaces_none(fake, tmp_path):
    fake.jobs[0]["urls"] = [FILES + "1", FILES + "2"]
    (tmp_path / "deck-2.png").write_bytes(b"mine")
    result = run("export", "DAdeck", "--output", "deck.png")
    assert result.exit_code == 1 and "deck-2.png" in result.said
    assert not (tmp_path / "deck-1.png").exists() and (tmp_path / "deck-2.png").read_bytes() == b"mine"
    assert run("export", "DAdeck", "--output", "deck.png", "--yes").exit_code == 0
    assert (tmp_path / "deck-2.png").read_bytes() == b"picture"


def test_canvas_own_reason_for_a_failed_job_is_shown(fake, tmp_path):
    fake.jobs = [{"status": "failed", "error": {"code": "license_required", "message": "No licence for PRO quality"}}]
    result = run("export", "DApro", "--output", "pro.png")
    assert result.exit_code == 1 and "No licence for PRO quality" in result.said
    assert not (tmp_path / "pro.png").exists()


def test_a_link_into_the_home_network_is_not_followed(fake, tmp_path):
    fake.jobs[0]["urls"] = ["https://192.168.1.1/poster.png"]
    result = run("export", "DAone", "--output", "poster.png")
    assert result.exit_code == 1 and "nothing was downloaded" in result.said
    assert not (tmp_path / "poster.png").exists()
