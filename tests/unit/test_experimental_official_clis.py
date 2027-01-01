"""`co vercel`, `co supabase`, `co n8n` (#4217), offline: each maker's program is a stand-in."""

import json
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import native
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
BUILD = [{"type": "stdout", "text": "Running build"}, {"type": "stderr", "text": "Error: Cannot find module './cart'"}]
SHOP = {"url": "shop-2-acme.vercel.app", "name": "shop", "state": "ERROR", "target": "production",
        "createdAt": 1798273580849, "meta": {"githubCommitRef": "main", "githubCommitMessage": "New cart"}}


def execution(number, status, workflow="w1"):
    return {"id": number, "status": status, "workflowId": workflow, "startedAt": "2026-12-26T08:25:42.576Z"}


@pytest.fixture
def program(monkeypatch):
    """The maker's program. answers maps a word of the command to (exit code, stdout, stderr); calls holds what ran."""
    fake = SimpleNamespace(calls=[], answers={}, installed=True, env=None)

    def run(words, **kwargs):
        fake.calls.append(words)
        fake.env = kwargs["env"]
        code, out, err = next(answer for word, answer in fake.answers.items() if word in words)
        return SimpleNamespace(returncode=code, stdout=out if isinstance(out, str) else json.dumps(out), stderr=err)

    monkeypatch.setattr(native.shutil, "which", lambda name: name if fake.installed else None)
    monkeypatch.setattr(native.subprocess, "run", run)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", {"VERCEL_TOKEN": "from-co-env"}.get)
    return fake


def ask(*words):
    result = runner.invoke(app, list(words))
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout.splitlines()[0])


def refused(*words):
    result = runner.invoke(app, list(words))
    assert isinstance(result.exception, ExperimentError), result.output
    return str(result.exception)


def test_the_build_log_of_a_failed_deployment_is_kept_although_vercel_ends_with_1(program):
    program.answers["inspect"] = (1, BUILD, "")
    assert ask("vercel", "logs", "dpl_2")["lines"][-1] == {"from": "stderr", "line": "Error: Cannot find module './cart'"}


def test_an_exit_code_without_a_log_is_still_a_failure(program):
    program.answers["inspect"] = (1, "", "Error: The token provided via VERCEL_TOKEN environment variable is not valid.")
    assert "Next: vercel login" in refused("vercel", "logs", "dpl_2")


def test_a_long_build_log_gives_its_end_and_says_how_long_it_is(program):
    program.answers["inspect"] = (0, [{"type": "stdout", "text": str(n)} for n in range(80)], "")
    found = ask("vercel", "logs", "dpl_1", "--limit", "2")
    assert [one["line"] for one in found["lines"]] == ["78", "79"] and found["lines_in_all"] == 80


def test_running_logs_come_one_object_a_line(program):
    line = {"timestamp": "2026-12-26T08:20:00.123Z", "level": "error", "message": "boom", "requestId": "r"}
    program.answers["logs"] = (0, f"{json.dumps(line)}\n{json.dumps(line)}\n", "")
    found = ask("vercel", "logs", "dpl_1", "--running", "--project", "shop", "--team", "acme")
    assert len(found["lines"]) == 2 and found["lines"][0]["line"] == "boom"
    assert "--project=shop" in program.calls[0] and "--scope=acme" in program.calls[0]


def test_no_running_logs_points_to_the_build_log(program):
    program.answers["logs"] = (0, "", "")
    found = ask("vercel", "logs", "dpl_2", "--running")
    assert found["lines"] == [] and "build log" in found["note"]


def test_failed_deployments_carry_their_branch_and_commit(program):
    program.answers["list"] = (0, {"contextName": "acme", "deployments": [SHOP, {**SHOP, "meta": None, "target": None}]}, "")
    found = ask("vercel", "deployments", "shop", "--failed")
    assert found["deployments"][0]["commit"] == "New cart" and found["deployments"][0]["made"] == "2026-12-26T08:26:20+00:00"
    assert found["deployments"][1]["for"] == "preview" and found["team"] == "acme"
    assert "--status=ERROR" in program.calls[0] and program.calls[0][:3] == ["vercel", "list", "shop"]


@pytest.mark.parametrize("words", [["vercel", "logs", "--", "--token=x"], ["vercel", "deployments", "--", "--yes"],
                                   ["supabase", "logs", "--project", "../other"], ["supabase", "query", "--", "-f"]])
def test_what_could_be_read_as_an_option_never_reaches_the_program(program, words):
    refused(*words)
    assert program.calls == []


def test_supabase_asks_the_hosted_project_unless_told_local(program):
    program.answers["query"] = (0, {"rows": [{"count": 128}], "warning": "untrusted"}, "")
    assert ask("supabase", "query", "select 1") == {"database": "the linked project", "rows": [{"count": 128}], "rows_in_all": 1}
    assert ask("supabase", "query", "select 1", "--project", "abcd")["database"] == "abcd"
    assert ask("supabase", "query", "select 1", "--local")["database"] == "on this computer"
    assert ["--remote" in program.calls[0], "--remote=abcd" in program.calls[1]] == [True, True]
    assert not any(word.startswith("--remote") for word in program.calls[2])
    assert all("--read-only" in words for words in program.calls)


def test_many_rows_are_cut_and_counted_and_a_warning_is_passed_on(program):
    advice = {"title": "Row Level Security is disabled", "message": "You MUST do this", "doc_url": "https://supabase.com/docs"}
    program.answers["query"] = (0, {"rows": [{"n": n} for n in range(300)], "advisory": advice}, "")
    found = ask("supabase", "query", "select n")
    assert len(found["rows"]) == 100 and found["rows_in_all"] == 300
    assert found["supabase_warns"] == "Row Level Security is disabled" and "MUST" not in json.dumps(found)


def test_a_statement_that_writes_keeps_supabases_reason(program):
    error = {"_tag": "Error", "error": {"code": "X", "message": "--read-only only allows SELECT (found: DELETE)"}}
    program.answers["query"] = (1, error, "Target: project shop")
    assert "found: DELETE" in refused("supabase", "query", "delete from orders")


def test_supabase_log_lines_are_short(program):
    line = {"id": "1", "timestamp": "2026-12-26T08:27:51Z", "service": "postgres", "level": "error", "event_message": "duplicate key",
            "log_attributes": {"a": "b"}}
    program.answers["logs"] = (0, [line], "Loading page 1…")
    assert ask("supabase", "logs", "--level", "error", "--service", "postgres")["lines"] == [
        {"time": "2026-12-26T08:27:51Z", "service": "postgres", "level": "error", "line": "duplicate key"}]
    assert "--remote" in program.calls[0]


def test_a_failed_run_says_which_step_stopped_it_and_leaves_its_data_out(program):
    run = {"data": {"resultData": {"error": {"message": "Billing API answered 503", "node": {"name": "Billing API"}},
                                   "runData": {"Every 10 s": [{"json": {"customer": "private"}}]}}}}
    program.answers |= {"get": (0, run, ""), "execution": (0, [execution("3", "error"), execution("4", "success", "gone")], ""),
                        "workflow": (0, [{"id": "w1", "name": "Send invoices"}], "")}
    found = ask("n8n", "executions")
    assert found["runs"][0] | {"started": None} == {"id": "3", "workflow": "Send invoices", "status": "error", "started": None,
                                                     "step": "Billing API", "reason": "Billing API answered 503"}
    assert found["runs"][1]["workflow"] == "gone" and "step" not in found["runs"][1] and "private" not in json.dumps(found)


def test_a_failed_run_that_n8n_kept_nothing_of(program):
    program.answers |= {"get": (0, {"data": None}, ""), "execution": (0, [execution("3", "error")], ""), "workflow": (0, [], "")}
    assert ask("n8n", "executions", "--failed")["runs"][0]["reason"] == "n8n kept no reason"
    assert "--status=error" in program.calls[0]


def test_workflows_say_which_are_on(program):
    program.answers["workflow"] = (0, [{"id": "w1", "name": "Send invoices", "active": False, "nodes": [1], "updatedAt": "now"}], "")
    assert ask("n8n", "workflows")["workflows"] == [{"id": "w1", "name": "Send invoices", "on": False, "changed": "now"}]


@pytest.mark.parametrize("words, install, said, sign_in", [
    (["vercel", "deployments"], "vercel", json.dumps({"reason": "login_required", "message": "You're not logged in."}), "vercel login"),
    (["supabase", "logs"], "supabase", json.dumps({"error": {"message": "Access token not provided."}}), "supabase login"),
    (["n8n", "workflows"], "@n8n/cli", " ›   Error: No n8n URL configured.\n ›   Hint: Run it", "n8n-cli login")])
def test_missing_and_signed_out_name_the_command_that_fixes_it(program, words, install, said, sign_in):
    program.answers["--json" if words[0] != "supabase" else "logs"] = (1, "", said)
    assert f"Next: {sign_in}" in refused(*words)
    program.installed = False
    assert f"Next: npm install -g {install}" in refused(*words)


def test_a_token_from_co_env_reaches_the_program_and_no_output(program):
    program.answers["list"] = (0, {"deployments": []}, "")
    assert "from-co-env" not in runner.invoke(app, ["vercel", "deployments"]).output
    assert program.env["VERCEL_TOKEN"] == "from-co-env"


def test_windows_runs_node_itself_so_cmd_never_reads_the_sql(program, tmp_path, monkeypatch):
    home = tmp_path / "node_modules/supabase"
    home.mkdir(parents=True)
    (home / "package.json").write_text('{"bin": {"supabase": "dist/supabase.js"}}', encoding="utf-8")
    monkeypatch.setattr(native.shutil, "which", lambda name: "node.exe" if name == "node" else str(tmp_path / "supabase.CMD"))
    program.answers["query"] = (0, {"rows": []}, "")
    ask("supabase", "query", "select 1 & 2")
    assert program.calls[0][:2] == ["node.exe", str(home / "dist/supabase.js")]
