"""`co weibo` (#4273), offline: weibo-cli is replaced by a function that answers in its shapes, with an invented list of calls."""

import json
import subprocess
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import weibo
from connectonion.cli.main import app

runner = CliRunner()
CALLS = {("statuses", "user_timeline/biz"): {}, ("statuses", "update/biz"): {"status": True},
         ("statuses", "upload/biz"): {"status": True, "pic": True}, ("statuses", "repost/biz"): {"id": True, "status": False},
         ("comments", "to_me/biz"): {}, ("comments", "show/biz"): {"id": True}, ("search", "statuses/limited"): {"q": True},
         ("article", "publish/biz"): {"title": True, "content": True}}


def _described(group, action):
    flags = [{"name": name, "type": "string", "required": need} for name, need in CALLS[group, action].items()]
    return {"group": group, "action": action, "description": "invented", "flags": flags}


@pytest.fixture
def cli(monkeypatch):
    """weibo-cli. cli.made holds the calls that reached Weibo; cli.fail makes them fail with that stderr."""
    cli = SimpleNamespace(made=[], ran=0, fail=None)

    def run(command, **options):
        cli.ran += 1
        words = command[1:-2]
        assert command[-2:] == ["--output", "json"] and options["stdin"] == subprocess.DEVNULL
        if words[:2] == ["auth", "whoami"]:
            answer = {"user": {"username": "invented_shop"}}
        elif words[:2] == ["commands", "list"]:
            answer = {"commands": [_described(*call) for call in CALLS if words[-1] in (call[0], "--all")]}
        elif words[:2] == ["commands", "show"]:
            answer = {"command": _described(*words[2:4])}
        elif cli.fail is not None:
            if isinstance(cli.fail, Exception):
                raise cli.fail
            return SimpleNamespace(returncode=1, stdout="", stderr=cli.fail)
        else:
            cli.made.append(words)
            answer = {"id": "5"}
        return SimpleNamespace(returncode=0, stdout=json.dumps(answer), stderr="")

    monkeypatch.setattr(weibo, "_program", lambda: ["weibo-cli"])
    monkeypatch.setattr(weibo.subprocess, "run", run)
    return cli


def co(*args):
    result = runner.invoke(app, ["weibo", *map(str, args)])
    return result.exit_code, json.loads(result.stdout) if result.exit_code == 0 else str(result.exception)


def test_search_and_comments_run_at_once(cli):
    assert co("search", "AI agent")[0] == 0 and co("comments")[0] == 0
    assert cli.made == [["search", "statuses/limited", "--q", "AI agent"], ["comments", "to_me/biz"]]


def test_a_post_is_shown_with_its_account_before_it_goes_out(cli):
    code, shown = co("post", "你好 a=b&c=d\n第二行")
    assert code == 0 and cli.made == []
    assert shown["body"] == {"status": "你好 a=b&c=d\n第二行"}
    assert shown["target"]["account"] == {"username": "invented_shop"} and shown["preview"] == "weibo-cli statuses update/biz"


def test_a_post_reaches_weibo_word_for_word(cli):
    text = '看 https://example.com/?a=1&b=2 "引号"\n第二行'
    code, made = co("post", text, "--yes")
    assert code == 0 and made["done"] == "weibo-cli statuses update/biz"
    assert cli.made == [["statuses", "update/biz", "--status", text]]


def test_a_picture_picks_the_call_that_takes_one(cli, tmp_path):
    (tmp_path / "a.png").write_bytes(b"x")
    co("post", "图", "--image", tmp_path / "a.png", "--yes")
    assert cli.made == [["statuses", "upload/biz", "--status", "图", "--pic", str((tmp_path / "a.png").resolve())]]


@pytest.mark.parametrize("name", ["gone.png", "notes.txt"])
def test_what_is_no_picture_is_refused_before_weibo_is_asked(cli, tmp_path, name):
    (tmp_path / "notes.txt").write_text("x")
    code, error = co("post", "图", "--image", tmp_path / name, "--yes")
    assert code == 1 and "is not a picture file" in error and cli.ran == 0


def test_two_calls_that_fit_are_named_and_none_is_guessed(cli, monkeypatch):
    monkeypatch.setitem(CALLS, ("statuses", "share/biz"), {"status": True})
    code, error = co("post", "x", "--yes")
    assert code == 1 and "update/biz, share/biz" in error and "--call" in error and cli.made == []
    assert co("post", "x", "--call", "share/biz", "--yes")[0] == 0
    assert cli.made[0][:2] == ["statuses", "share/biz"]


def test_a_text_that_starts_with_dashes_is_joined_to_its_name(cli):
    co("post", "--yes", "--", "-- 你好")
    assert cli.made == [["statuses", "update/biz", "--status=-- 你好"]]


@pytest.mark.parametrize("text, said", [("-- a=b", "holds a ="), ("  ", "status is empty")])
def test_a_text_that_cannot_be_passed_whole_is_refused(cli, text, said):
    code, error = co("post", "--yes", "--", text)
    assert code == 1 and said in error and cli.ran == 0


def test_run_looks_things_up_at_once_and_previews_the_rest(cli):
    assert co("run", "comments", "show/biz", '{"id": 12}') == (0, {"id": "5"})
    code, shown = co("run", "article", "publish/biz", '{"title": "T", "content": "x"}')
    assert code == 0 and shown["preview"] == "weibo-cli article publish/biz"
    assert cli.made == [["comments", "show/biz", "--id", "12"]]


def test_run_takes_a_long_article_from_a_file(cli, tmp_path):
    (tmp_path / "a.json").write_text('{"title": "T", "content": "长文"}', encoding="utf-8")
    co("run", "article", "publish/biz", "--input-file", tmp_path / "a.json", "--yes")
    assert cli.made == [["article", "publish/biz", "--title", "T", "--content", "长文"]]


@pytest.mark.parametrize("args, said", [
    (("article", "publish/biz", '{"title": "T"}'), "also needs content"),
    (("comments", "show/biz", '{"id": "1", "output": "raw"}'), "has no output"),
    (("comments", "show/biz", "{"), "not valid JSON"),
    (("comments", "show/biz", "[]"), "are a JSON object"),
    (("--", "--help", "x"), "not a name from Weibo's list"),
])
def test_run_refuses_wrong_inputs_by_name(cli, args, said):
    code, error = co("run", *args)
    assert code == 1 and said in error and cli.made == []


@pytest.mark.parametrize("stderr, said", [
    ("缺少登录令牌。请优先确认\nA) 注册", "Next: weibo-cli auth login"),
    ('{"error": {"code": "UNAUTHORIZED", "message": "gone"}}', "Next: weibo-cli auth login"),
    ('{"error": {"code": "TRIAL_API_QUOTA_EXCEEDED", "message": "体验额度已用完"}}', "体验额度已用完"),
    ('{"error": {"code": "NOT_FOUND", "message": "Unknown"}}', "Next: co weibo calls"),
    ('{"code": "NETWORK_ERROR", "message": "fetch failed"}', "Next: try again"),
])
def test_what_weibo_refuses_ends_in_a_next_step(cli, stderr, said):
    cli.fail = stderr
    code, error = co("search", "x")
    assert code == 1 and said in error


@pytest.mark.parametrize("failure", ['{"code": "NETWORK_ERROR", "message": "x"}', subprocess.TimeoutExpired("weibo-cli", 1)])
def test_a_post_whose_answer_got_lost_may_be_out(cli, failure):
    cli.fail = failure
    code, error = co("post", "x", "--yes")
    assert code == 1 and "may have done it all the same" in error and "user_timeline/biz" in error


def test_only_weibos_own_program_is_started(monkeypatch, tmp_path):
    names = {"weibo-cli": str(tmp_path / "weibo-cli"), "node": "node"}
    monkeypatch.setattr(weibo.shutil, "which", names.get)
    (tmp_path / "weibo-cli").write_text("somebody else's")
    assert "is not the one from Weibo" in co("whoami")[1]
    script = tmp_path / "node_modules/@weibo-ai/weibo-cli/dist/index.js"
    script.parent.mkdir(parents=True)
    script.write_text("")
    assert weibo._program() == ["node", str(script)]
    names["weibo-cli"] = None
    assert "npm install -g @weibo-ai/weibo-cli" in co("whoami")[1]
