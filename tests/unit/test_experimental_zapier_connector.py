"""co zapier hands Zapier's own CLI the calls its reference documents, and acts only on --yes (#4196)."""

import json
import subprocess
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, zapier
from connectonion.cli.main import app

runner = CliRunner()
WRITE = ["zapier", "run", "slack", "write", "channel_message", '{"text": "你好 & bye"}', "--connection", "12"]


@pytest.fixture
def sdk(monkeypatch):
    """A stand-in for zapier-sdk: `answers` maps its command to (exit code, stdout) or an exception."""
    fake = SimpleNamespace(calls=[], options=[], answers={}, settings={})

    def run(args, **options):
        fake.calls.append(args[1:])
        fake.options.append(options)
        answer = fake.answers.get(args[1], (0, '{"data": []}'))
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(returncode=answer[0], stdout=answer[1])

    monkeypatch.setattr(zapier.shutil, "which", lambda name: "/bin/" + name)
    monkeypatch.setattr(zapier.subprocess, "run", run)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: fake.settings.get(name))
    return fake


@pytest.mark.parametrize("args,sent", [
    (["apps", "type form"], ["list-apps", "--search", "type form", "--page-size", "20", "--max-items", "20"]),
    (["actions", "slack", "-n", "5", "--cursor", "c1"],
     ["list-actions", "slack", "--page-size", "5", "--max-items", "5", "--cursor", "c1"]),
    (["show", "slack", "write", "channel_message", "--connection", "12"],
     ["get-action-input-fields-schema", "slack", "write", "channel_message", "--connection", "12"]),
    (["connections", "slack"], ["list-connections", "slack", "--page-size", "100", "--max-items", "100"]),
    (["connect", "slack"], ["get-connection-start-url", "slack"]),
])
def test_lookups_ask_for_json_and_cannot_wait_for_input(args, sent, sdk):
    result = runner.invoke(app, ["zapier", *args])
    assert result.exit_code == 0, result.output
    assert sdk.calls == [[*sent, "--json"]]
    assert sdk.options[0]["stdin"] == subprocess.DEVNULL


@pytest.mark.parametrize("kind", ["read", "read_bulk", "search"])
def test_reading_types_run_at_once_and_stop_after_one_page(kind, sdk):
    sdk.answers["run-action"] = (0, '{"data": [{"id": "名"}], "nextCursor": "c2"}\n')
    result = runner.invoke(app, ["zapier", "run", "slack", kind, "user", '{"q": "a"}'])
    assert result.exit_code == 0, result.output
    assert result.stdout == '{"data": [{"id": "名"}], "nextCursor": "c2"}\n'
    assert sdk.calls == [["run-action", "slack", kind, "user", "--inputs", '{"q": "a"}',
                          "--page-size", "50", "--max-items", "50", "--json"]]


@pytest.mark.parametrize("kind", ["write", "search_or_write", "search_and_write", "filter", "run", "READ", "a_new_type"])
def test_every_other_type_says_what_it_would_do_and_runs_only_with_yes(kind, sdk):
    sdk.answers["get-action"] = (0, '{"data": {"title": "Send Message", "description": "Posts to a channel."}}')
    args = ["zapier", "run", "slack", kind, "thing", '{"text": "Hi"}', "--connection", "12"]
    preview = json.loads(runner.invoke(app, args).stdout)
    assert sdk.calls == [["get-action", "slack", kind, "thing", "--json"]]
    assert preview["body"] == {"text": "Hi"} and "cannot undo" in preview["preview"]
    assert preview["target"] == {"app": "slack", "action_type": kind, "action": "thing", "connection": "12",
                                 "title": "Send Message", "description": "Posts to a channel."}
    assert runner.invoke(app, [*args, "--yes"]).exit_code == 0
    assert sdk.calls[1][:4] == ["run-action", "slack", kind, "thing"]


def test_a_write_carries_a_new_key_each_time_and_says_it_before_waiting(sdk):
    sdk.answers["run-action"] = subprocess.TimeoutExpired("zapier-sdk", 900)
    keys = []
    for _ in range(2):
        result = runner.invoke(app, [*WRITE, "--yes"])
        keys.append(sdk.calls[-1][sdk.calls[-1].index("--idempotency-key") + 1])
        assert isinstance(result.exception, api.ExperimentError)
        assert f"--key {keys[-1]}" in result.stderr
    assert keys[0] != keys[1]
    assert json.loads(sdk.calls[0][sdk.calls[0].index("--inputs") + 1]) == {"text": "你好 & bye"}


def test_a_given_key_is_sent_unchanged(sdk):
    assert runner.invoke(app, [*WRITE, "--key", "k1", "--yes"]).exit_code == 0
    assert sdk.calls[0][-3:] == ["--idempotency-key", "k1", "--json"]


@pytest.mark.parametrize("wrap", [lambda items: items, lambda items: {"data": items, "nextCursor": "c2"}])
def test_each_action_is_marked_reads_or_acts(wrap, sdk):
    kinds = ["read", "read_bulk", "search", "write", "search_or_write", "a_new_type"]
    sdk.answers["list-actions"] = (0, json.dumps(wrap([{"key": kind, "action_type": kind} for kind in kinds])))
    answer = json.loads(runner.invoke(app, ["zapier", "actions", "slack"]).stdout)
    items = answer if isinstance(answer, list) else answer["data"]
    assert [item["effect"] for item in items] == ["reads"] * 3 + ["acts"] * 3
    assert isinstance(answer, list) or answer["nextCursor"] == "c2"


def test_an_answer_that_is_not_a_list_names_the_version_co_needs(sdk):
    sdk.answers["list-actions"] = (0, "Slack actions:")
    assert "0.88.0" in str(runner.invoke(app, ["zapier", "actions", "slack"]).exception)


def test_missing_program_names_the_one_command_that_installs_it(monkeypatch):
    monkeypatch.setattr(zapier.shutil, "which", lambda name: None)
    failure = runner.invoke(app, ["zapier", "apps", "x"]).exception
    assert isinstance(failure, api.ExperimentError)
    assert str(failure).endswith("Next: npm install -g @zapier/zapier-sdk-cli")


@pytest.mark.parametrize("args,signed_in,following", [
    (["apps", "x"], 1, "zapier-sdk login"),
    (WRITE[1:] + ["--yes"], 1, "zapier-sdk login"),
    (["run", "slack", "read", "user"], 0, "co zapier connections slack"),
    (WRITE[1:] + ["--yes"], 0, "co zapier show slack write channel_message"),
    (["actions", "slak"], 0, 'co zapier apps "slak"'),
])
def test_a_refusal_keeps_zapiers_answer_and_names_one_next_command(args, signed_in, following, sdk):
    refusal = '{"errors": [{"code": "X"}]}\n'
    for command in ("list-apps", "list-actions", "run-action"):
        sdk.answers[command] = (3, refusal)
    sdk.answers["get-profile"] = (signed_in, "")
    result = runner.invoke(app, ["zapier", *args])
    assert result.exit_code == 3
    assert result.stdout == refusal
    assert result.stderr.splitlines()[-1] == f"Next: {following}"
    assert result.stderr.count("Next: ") == 1


@pytest.mark.parametrize("data,following", [([], "co zapier connect slack"), ([{"id": "12"}], "co zapier run slack")])
def test_connections_says_whether_to_connect_or_run(data, following, sdk):
    sdk.answers["list-connections"] = (0, json.dumps({"data": data}))
    assert following in runner.invoke(app, ["zapier", "connections", "slack"]).stderr


def test_a_servers_credentials_go_to_zapier_and_nowhere_else(sdk):
    sdk.settings = {"ZAPIER_CREDENTIALS_CLIENT_ID": "id-1", "ZAPIER_CREDENTIALS_CLIENT_SECRET": "secret-1"}
    result = runner.invoke(app, ["zapier", "apps", "x"])
    assert sdk.options[0]["env"]["ZAPIER_CREDENTIALS_CLIENT_SECRET"] == "secret-1"
    assert "secret-1" not in str(sdk.calls) + result.output


@pytest.mark.parametrize("inputs", ["{text: Hi}", '["Hi"]', '"Hi"'])
def test_inputs_must_be_one_json_object(inputs, sdk):
    assert runner.invoke(app, ["zapier", "run", "slack", "read", "user", inputs]).exit_code == 2
    assert not sdk.calls


def test_inputs_come_from_a_file_or_stdin_but_not_twice(sdk):
    args = ["zapier", "run", "slack", "read", "user", "--input-file", "-"]
    assert runner.invoke(app, args, input='{"q": "名"}').exit_code == 0
    assert json.loads(sdk.calls[0][5]) == {"q": "名"}
    assert runner.invoke(app, [*args, "{}"], input="{}").exit_code == 2


def test_windows_runs_node_itself_so_cmd_never_reads_the_inputs(sdk, tmp_path, monkeypatch):
    script = tmp_path / "node_modules/@zapier/zapier-sdk-cli/bin/zapier-sdk.mjs"
    monkeypatch.setattr(zapier.shutil, "which",
                        lambda name: str(tmp_path / "zapier-sdk.CMD") if name == "zapier-sdk" else "node.exe")
    assert isinstance(runner.invoke(app, ["zapier", "apps", "x"]).exception, api.ExperimentError)
    script.parent.mkdir(parents=True)
    script.touch()
    assert zapier._program() == ["node.exe", str(script)]
