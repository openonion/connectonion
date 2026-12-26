"""co heygen (#4286): one video is paid for once. HeyGen's program is played by a function; nothing leaves this computer."""

import json
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import heygen

ANNA = {"id": "anna", "name": "Anna", "avatar_type": "studio_avatar", "default_voice_id": "v1"}


@pytest.fixture
def studio(monkeypatch, tmp_path):
    """HeyGen's program. calls holds the words of each run, orders what was sent to be made."""
    studio = SimpleNamespace(calls=[], orders=[], states=["processing", "completed"], now=0.0, code=0, says="",
                             presenter=ANNA, account={"billing_type": "wallet", "wallet": {"remaining_balance": 19.5}})

    def answer(words, body):
        if words[:3] == ["avatar", "looks", "get"]:
            return {"data": studio.presenter}
        if words[:3] == ["avatar", "looks", "list"]:
            return {"data": [ANNA], "next_token": "more"}
        if words[:2] == ["voice", "list"]:
            return {"data": [{"voice_id": "v2", "name": "Mei", "language": "Chinese"}], "next_token": None}
        if words[:1] == ["user"]:
            return {"data": studio.account}
        if words[:2] == ["video", "create"]:
            studio.orders.append((words[words.index("--idempotency-key") + 1], json.loads(body)))
            return {"data": {"video_id": "vid1", "status": "waiting"}}
        if words[:2] == ["video", "get"]:
            state = studio.states.pop(0) if len(studio.states) > 1 else studio.states[0]
            return {"data": {"id": "vid1", "status": state, "duration": 12.4, "failure_message": "Not allowed"}}
        return {"path": words[-1]}

    def run(command, input, **kwargs):
        words = command[1:]
        studio.calls.append(words)
        if studio.code:
            return SimpleNamespace(returncode=studio.code, stdout="", stderr=studio.says)
        return SimpleNamespace(returncode=0, stdout=json.dumps(answer(words, input)), stderr="")

    monkeypatch.setattr(heygen.shutil, "which", lambda name: name)
    monkeypatch.setattr(heygen.subprocess, "run", run)
    monkeypatch.setattr(heygen, "time", SimpleNamespace(monotonic=lambda: studio.now,
                                                        sleep=lambda s: setattr(studio, "now", studio.now + s)))
    (tmp_path / "script.txt").write_text("Hello, this is our release.\n", encoding="utf-8")
    studio.words = ["video", "anna", "--input-file", str(tmp_path / "script.txt"), "--output"]
    studio.folder = tmp_path
    return studio


def run(*words):
    return CliRunner().invoke(heygen.heygen_app, [str(word) for word in words])


def test_a_preview_says_what_is_left_and_orders_nothing(studio):
    shown = json.loads(run(*studio.words, studio.folder / "a.mp4").stdout)
    assert shown["body"]["account"]["left"] == {"remaining_balance": 19.5} and shown["target"]["presenter"] == "Anna"
    assert shown["body"]["about_seconds"] == 2 and "paid credit" in shown["note"] and studio.orders == []


def test_the_id_is_printed_before_the_wait_so_a_cut_short_run_loses_nothing(studio):
    result = run(*studio.words, studio.folder / "a.mp4", "--yes")
    assert "co heygen save vid1 --output" in result.stderr
    assert json.loads(result.stdout)["saved"] == str(studio.folder / "a.mp4")
    assert studio.calls[-1][:3] == ["video", "download", "vid1"]


def test_the_same_words_carry_the_same_key_whatever_the_file_is_called(studio):
    for name in ("a.mp4", "b.mp4"):
        run(*studio.words, studio.folder / name, "--yes")
    run(*studio.words, studio.folder / "c.mp4", "--shape", "9:16", "--yes")
    first, second, tall = [key for key, _ in studio.orders]
    assert first == second != tall


def test_a_video_that_takes_too_long_says_how_to_fetch_it(studio):
    studio.states = ["processing"]
    result = run(*studio.words, studio.folder / "a.mp4", "--minutes", 1, "--yes")
    assert "paid for" in str(result.exception) and "co heygen save vid1" in str(result.exception)
    assert len(studio.orders) == 1


def test_a_refused_script_is_told_with_heygens_reason(studio):
    studio.states = ["failed"]
    result = run(*studio.words, studio.folder / "a.mp4", "--yes")
    assert "Not allowed" in str(result.exception) and "change the script" in str(result.exception)


def test_save_orders_nothing(studio):
    assert json.loads(run("save", "vid1", "--output", studio.folder / "a.mp4").stdout)["seconds"] == 12.4
    assert studio.orders == []


@pytest.mark.parametrize("name", ["a.mov", "script.txt", "missing/a.mp4"])
def test_a_file_that_cannot_be_written_stops_it_before_heygen_is_asked(studio, name):
    assert "--output" in str(run(*studio.words, studio.folder / name, "--yes").exception) and studio.calls == []


def test_a_file_that_is_there_stays_as_it_is(studio):
    (studio.folder / "a.mp4").write_bytes(b"mine")
    assert "new file" in str(run("save", "vid1", "--output", studio.folder / "a.mp4").exception)
    assert (studio.folder / "a.mp4").read_bytes() == b"mine" and studio.calls == []


def test_an_empty_script_is_refused_before_heygen_is_asked(studio):
    (studio.folder / "script.txt").write_text(" \n", encoding="utf-8")
    assert "empty" in str(run(*studio.words, studio.folder / "a.mp4", "--yes").exception) and studio.calls == []


def test_a_presenter_without_a_voice_needs_one(studio):
    studio.presenter = {**ANNA, "default_voice_id": None}
    assert "co heygen voices" in str(run(*studio.words, studio.folder / "a.mp4", "--yes").exception)
    assert studio.orders == []
    run(*studio.words, studio.folder / "a.mp4", "--voice", "v2", "--yes")
    assert studio.orders[0][1]["voice_id"] == "v2"


def test_chinese_is_counted_by_character(studio):
    assert heygen._length("你好" * 45) == 20 and heygen._length("one two three four five") == 2


def test_lists_give_ids_and_the_next_page(studio):
    found = json.loads(run("presenters", "--mine").stdout)
    assert found["presenters"][0]["id"] == "anna" and found["next_page"] == "more"
    assert "private" in studio.calls[0]
    assert json.loads(run("voices", "--language", "Chinese").stdout)["voices"][0]["id"] == "v2"


def test_a_missing_program_prints_how_to_install_it(studio, monkeypatch):
    monkeypatch.setattr(heygen.shutil, "which", lambda name: None)
    assert "Next: curl" in str(run("left").exception)


@pytest.mark.parametrize("code, says, told", [
    (3, "{}", "heygen auth status"),
    (1, '{"error": {"message": "Out of credit"}}', "Out of credit"),
    (1, "panic: something", "panic: something"),
    (1, "", "no reason"),
])
def test_a_failure_is_told_in_heygens_words(studio, code, says, told):
    studio.code, studio.says = code, says
    assert told in str(run("left").exception)
