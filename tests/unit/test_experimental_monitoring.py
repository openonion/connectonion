"""`co sentry`, `co grafana`, `co posthog`, `co datadog` (#4252), offline: each maker's program is a stand-in."""

import json
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import native
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
ISSUE = {"id": "45", "shortId": "SHOP-7", "title": "TimeoutError", "culprit": "orders.checkout", "level": "error",
         "status": "unresolved", "count": "128", "userCount": 41, "firstSeen": "2026-12-26T06:02:11Z",
         "lastSeen": "2026-12-26T08:01:40Z", "permalink": "https://acme.example/issues/45/", "logger": None}


def alert(name, state):
    return {"ruleUid": "u", "ruleName": name, "state": state, "activeAt": "2026-12-26T08:06:30Z", "value": "2",
            "labels": {"severity": "page"}, "annotations": None}


def stream(app_name, *lines):
    return {"stream": {"app": app_name}, "values": [{"timestamp": f"{at}000000000", "line": line} for at, line in lines]}


@pytest.fixture
def program(monkeypatch):
    """The maker's program. program.calls holds its words, and a test sets what it answers."""
    fake = SimpleNamespace(calls=[], code=0, out="{}", err="", stdin=None, env=None, installed=True)

    def run(words, **kwargs):
        fake.calls.append(words)
        fake.stdin, fake.env = kwargs["input"], kwargs["env"]
        return SimpleNamespace(returncode=fake.code, stdout=fake.out, stderr=fake.err)

    monkeypatch.setattr(native.shutil, "which", lambda name: name if fake.installed else None)
    monkeypatch.setattr(native.subprocess, "run", run)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", {"GRAFANA_TOKEN": "from-co-env"}.get)
    return fake


def ask(program, *words, answer=None):
    if answer is not None:
        program.out = json.dumps(answer)
    result = runner.invoke(app, list(words))
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout.splitlines()[0])


def refused(*words):
    result = runner.invoke(app, list(words))
    assert isinstance(result.exception, ExperimentError), result.output
    return str(result.exception)


def test_an_alert_that_grafana_cannot_check_is_never_silent(program):
    found = ask(program, "grafana", "alerts", answer=[alert("nginx errors", "Error"), alert("disk", "Normal"), alert("queue", "NoData")])
    assert found["alerts"] == []
    assert [one["name"] for one in found["cannot_check"]] == ["nginx errors", "queue"]
    assert found["alerts_in_all"] == 3


@pytest.mark.parametrize("state, names", [("firing", ["a", "d"]), ("pending", ["b"]), ("inactive", ["c"])])
def test_alerts_are_sorted_by_state(program, state, names):
    every = [alert("a", "Alerting"), alert("b", "Pending"), alert("c", "Normal"), alert("d", "Alerting (NoData)")]
    found = ask(program, "grafana", "alerts", "--state", state, answer=every)
    assert [one["name"] for one in found["alerts"]] == names and found["cannot_check"] == []


def test_a_state_that_does_not_exist_is_refused_before_grafana_is_asked(program):
    assert "firing, pending or inactive" in refused("grafana", "alerts", "--state", "ok")
    assert program.calls == []


def test_log_lines_of_several_streams_come_newest_first(program):
    found = ask(program, "grafana", "logs", '{app=~"web|db"} |= "error"', "--since", "2h", answer={"status": "success", "data": {
        "resultType": "streams", "result": [stream("web", (1798272322, "old"), (1798272330, "newest")), stream("db", (1798272325, "middle"))]}})
    assert [(one["line"], one["from"]["app"]) for one in found["lines"]] == [("newest", "web"), ("middle", "db"), ("old", "web")]
    assert found["lines"][2]["time"] == "2026-12-26T08:05:22+00:00"
    assert program.calls[0][:4] == ["gcx", "logs", "query", '{app=~"web|db"} |= "error"'] and "--since=2h" in program.calls[0]


def test_no_lines_says_that_a_wrong_label_looks_the_same(program):
    found = ask(program, "grafana", "logs", '{app="ngnix"}', answer={"data": {"result": []}})
    assert found["lines"] == [] and "gcx logs labels" in found["note"]


def test_a_very_long_line_is_cut_and_says_so(program):
    found = ask(program, "grafana", "logs", '{app="web"}', answer={"data": {"result": [stream("web", (1798272322, "x" * 1500))]}})
    assert found["lines"][0]["line"].endswith("x... (500 more characters)")


def test_a_log_query_cannot_become_an_option(program):
    assert "labels in braces" in refused("grafana", "logs", "--", "--config=/elsewhere")
    assert program.calls == []


def test_a_token_from_co_env_reaches_the_program_and_no_output(program):
    program.out = "[]"
    result = runner.invoke(app, ["grafana", "alerts"])
    assert program.env["GRAFANA_TOKEN"] == "from-co-env" and "from-co-env" not in result.output


def test_issues_are_short_and_carry_the_id_that_explain_takes(program):
    found = ask(program, "sentry", "issues", "acme/shop", answer={"data": [ISSUE], "hasMore": True})
    assert found["issues"][0]["id"] == "SHOP-7" and found["issues"][0]["events"] == "128" and found["more"] is True
    assert "logger" not in found["issues"][0] and "--query=is:unresolved" in program.calls[0]


@pytest.mark.parametrize("where", ["shop", "--org=x", "a/b/c"])
def test_a_place_that_is_not_org_and_project_is_refused(program, where):
    refused("sentry", "issues", "--", where)
    assert program.calls == []


def test_explain_says_what_it_uses_and_waits_for_yes(program):
    shown = ask(program, "sentry", "explain", "acme/SHOP-7")
    assert "credit" in shown["note"] and program.calls == []
    assert ask(program, "sentry", "explain", "acme/SHOP-7", "--yes", answer=[{"rootCauses": []}]) == [{"rootCauses": []}]
    assert program.calls == [["sentry", "issue", "explain", "acme/SHOP-7", "--json"]]


def test_an_issue_id_cannot_become_an_option(program):
    refused("sentry", "explain", "--yes", "--", "--force")
    assert program.calls == []


def test_sql_goes_in_through_stdin_whole(program):
    sql = "select event, count() from events where a & b"
    assert ask(program, "posthog", "query", sql, answer={"columns": [], "rows": []}) == {"columns": [], "rows": []}
    assert program.stdin == sql and sql not in program.calls[0]


def test_a_query_that_still_runs_is_an_answer(program):
    program.code = 4
    assert ask(program, "posthog", "query", "select 1", answer={"status": "running", "next": "hog query run --wait 01"})["next"]


def test_datadog_runs_read_only(program):
    log = {"attributes": {"timestamp": "2026-12-26T08:01:40Z", "service": "checkout", "host": "web-1", "status": "error", "message": "late"}}
    found = ask(program, "datadog", "logs", "status:error", "--from", "3h", answer={"data": [log]})
    assert found["lines"][0]["line"] == "late" and found["lines"][0]["from"]["service"] == "checkout"
    assert program.calls[0][:2] == ["pup", "--read-only"] and "--from=3h" in program.calls[0]


@pytest.mark.parametrize("words, fix", [
    (["sentry", "issues"], "npm install -g sentry"), (["grafana", "alerts"], "brew install gcx"),
    (["posthog", "query", "select 1"], "npm install -g hog"), (["datadog", "logs", "x"], "npm install -g @datadog/pup")])
def test_a_missing_program_names_its_install_command(program, words, fix):
    program.installed = False
    assert f"Next: {fix}" in refused(*words)


@pytest.mark.parametrize("words, out, err, fix", [
    (["sentry", "issues"], "", "Error: Not authenticated. Run 'sentry auth login' first.", "sentry auth login"),
    (["grafana", "alerts"], json.dumps({"error": {"summary": "Authentication failed", "details": "Invalid API key (HTTP 401)"}}), "", "gcx login"),
    (["posthog", "query", "select 1"], "", json.dumps({"error": {"message": "hog couldn't find PostHog credentials."}}), "hog auth login --read-only"),
    (["datadog", "logs", "x"], "", "Warning: no keychain\nError: authentication required: set DD_API_KEY", "pup auth login")])
def test_signed_out_names_the_sign_in_command(program, words, out, err, fix):
    program.code, program.out, program.err = 3, out, err
    assert f"Next: {fix}" in refused(*words)


def test_any_other_refusal_keeps_the_programs_own_reason(program):
    program.code, program.out = 1, json.dumps({"error": {"summary": "Invalid query", "details": "parse error at line 1"}})
    said = refused("grafana", "logs", '{app="nginx')
    assert "Invalid query. parse error at line 1. Next: gcx --help" in said


def test_windows_runs_node_itself_so_cmd_never_reads_the_query(program, tmp_path, monkeypatch):
    home = tmp_path / "node_modules/sentry"
    home.mkdir(parents=True)
    (home / "package.json").write_text('{"bin": {"sentry": "dist/bin.cjs"}}', encoding="utf-8")
    monkeypatch.setattr(native.shutil, "which", lambda name: "node.exe" if name == "node" else str(tmp_path / "sentry.CMD"))
    ask(program, "sentry", "issues", "--query", "a & b", answer={"data": []})
    assert program.calls[0][:2] == ["node.exe", str(home / "dist/bin.cjs")]
