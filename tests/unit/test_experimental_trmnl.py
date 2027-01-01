"""`co trmnl` (#4284), offline: one note on an e-ink screen."""

import json
import zipfile
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
ADDRESS = "https://trmnl.com/api/custom_plugins/11111111-2222-3333-4444-555555555555"


@pytest.fixture
def screen(monkeypatch):
    """TRMNL, with an answer a test can replace. screen.posts holds what was sent."""
    screen = SimpleNamespace(address=ADDRESS, posts=[], answer=httpx.Response(200, json={"message": None}))

    def respond(method, url, **kwargs):
        screen.posts.append((method, url, kwargs["json"]))
        if isinstance(screen.answer, Exception):
            raise screen.answer
        return screen.answer

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: screen.address if name == "TRMNL_WEBHOOK_URL" else None)
    return screen


def trmnl(*args, **kwargs):
    result = runner.invoke(app, ["trmnl", *args], **kwargs)
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args, **kwargs):
    error = runner.invoke(app, ["trmnl", *args], **kwargs).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_a_note_is_a_preview_until_yes(screen):
    answer = trmnl("show", "Build failed on main", "--title", "CI")
    assert answer["body"]["lines"] == ["Build failed on main"] and "--yes" in answer["next"]
    assert screen.posts == []


def test_a_note_is_sent_with_the_time_it_was_written(screen):
    trmnl("show", "Build failed\non main", "--title", "CI", "--yes")
    [(method, url, body)] = screen.posts
    note = body["merge_variables"]
    assert (method, url) == ("POST", ADDRESS)
    assert (note["title"], note["lines"], note["big"]) == ("CI", ["Build failed", "on main"], True)
    assert ":" in note["time"]


def test_the_address_is_never_printed(screen):
    shown = runner.invoke(app, ["trmnl", "show", "hello", "--yes"]).output
    screen.answer = httpx.Response(500)
    assert "11111111" not in shown + failure("show", "hello", "--yes")


def test_lines_come_from_a_file_or_stdin(screen, tmp_path):
    day = json.dumps({"title": "Today", "lines": ["09:30 dentist", "13:00 午饭"]})
    (tmp_path / "today.json").write_text(day, encoding="utf-8")
    for answer in (trmnl("show", "--input-file", str(tmp_path / "today.json")), trmnl("show", "--input-file", "-", input=day)):
        assert (answer["body"]["title"], answer["body"]["lines"]) == ("Today", ["09:30 dentist", "13:00 午饭"])


@pytest.mark.parametrize("content", ['["a"]', '{"title": "x"}', '{"lines": "a"}', '{"lines": [1]}', '{"title": 3, "lines": ["a"]}'])
def test_a_file_of_another_shape_is_told_the_right_one(screen, content):
    assert '"lines": [' in failure("show", "--input-file", "-", input=content)


def test_small_letters_are_used_when_large_ones_would_not_fit(screen):
    assert trmnl("show", "\n".join(["bins out"] * 6))["body"]["big"] is False
    assert trmnl("show", "人" * 55)["body"]["big"] is True
    assert trmnl("show", "人" * 56)["body"]["big"] is False


@pytest.mark.parametrize("text", ["\n".join("0123456789"), "a" * 487, "人" * 244])
def test_a_note_that_would_be_cut_off_is_refused(screen, text):
    assert "does not fit" in failure("show", text, "--yes")
    assert screen.posts == []


@pytest.mark.parametrize("text,found", [("tests ✅ 412", "✅"), ("deploy 🟢", "🟢"), ("⚠️ heat", "⚠️")])
def test_emoji_are_refused_and_named(screen, text, found):
    assert found in failure("show", text, "--yes")
    assert screen.posts == []


def test_plain_signs_are_kept(screen):
    assert trmnl("show", "✓ tests → ★ done, 25°C")["body"]["lines"] == ["✓ tests → ★ done, 25°C"]


def test_an_emoji_in_the_title_is_refused_too(screen):
    assert "✅" in failure("show", "all good", "--title", "CI ✅")


@pytest.mark.parametrize("args", [(), ("hi", "--input-file", "a.json"), ("--title", "x", "--input-file", "a.json")])
def test_the_note_comes_from_one_place(screen, args):
    assert "--input-file" in failure("show", *args)


def test_an_empty_note_points_to_clear(screen):
    assert "co trmnl clear" in failure("show", " \n ")


def test_clear_sends_a_note_with_nothing_in_it(screen):
    assert "preview" in trmnl("clear") and screen.posts == []
    trmnl("clear", "--yes")
    assert screen.posts[0][2] == {"merge_variables": {"title": "", "lines": [], "big": False, "time": ""}}


@pytest.mark.parametrize("status,said", [(403, "Developer edition"), (404, "no plugin at this address"), (429, "5 minutes")])
def test_each_refusal_says_what_to_do(screen, status, said):
    screen.answer = httpx.Response(status)
    assert said in failure("show", "hi", "--yes")


def test_trmnls_own_reason_is_passed_on(screen):
    screen.answer = httpx.Response(422, json={"message": "Plugin strategy is not webhook"})
    assert "Plugin strategy is not webhook" in failure("show", "hi", "--yes")


def test_no_answer_says_that_repeating_is_safe(screen):
    screen.answer = httpx.ReadTimeout("slow")
    assert "again is safe" in failure("show", "hi", "--yes")


@pytest.mark.parametrize("address", ["https://trmnl.com/plugin_settings/12/edit", "https://trmnl.com", "https://trmnl.com/api/custom_plugins/"])
def test_an_address_that_is_no_webhook_is_refused_before_anything_is_sent(screen, address):
    screen.address = address
    assert "Webhook URL" in failure("show", "hi", "--yes") and screen.posts == []


@pytest.mark.parametrize("address", ["http://192.168.1.9:4567/api/custom_plugins/ab-1", "http://localhost:4567/webhook"])
def test_a_server_at_home_works_the_same_way(screen, address):
    screen.address = address
    trmnl("show", "hi", "--yes")
    assert screen.posts[0][1] == address


def test_the_layout_is_a_file_trmnl_can_import(tmp_path):
    file = tmp_path / "note.zip"
    assert trmnl("layout", "--output", str(file))["written"] == str(file)
    with zipfile.ZipFile(file) as archive:
        assert sorted(archive.namelist()) == ["full.liquid", "settings.yml"]
        assert "strategy: webhook" in archive.read("settings.yml").decode()
        assert "{{ line | escape }}" in archive.read("full.liquid").decode()
    assert "exists already" in failure("layout", "--output", str(file))
