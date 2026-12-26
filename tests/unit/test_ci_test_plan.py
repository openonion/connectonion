"""What a pull request runs (scripts/ci_test_plan.py): its own tests, and everything when it touches shared code."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import ci_test_plan as ci  # noqa: E402
from ci_test_shard import shard, test_files  # noqa: E402


def test_one_connection_runs_its_own_tests_and_the_checks_of_the_repository():
    tests = ci.selected(["connectonion/cli/commands/gdrive_commands.py", "docs/cli/gdrive.md"])
    assert {"tests/unit/test_gdrive_commands.py", "tests/e2e/cli/test_cli_gdrive.py", *ci.ALWAYS, *ci.CLI} <= set(tests)
    assert not [test for test in tests if "test_rem_reader" in test]
    assert len(tests) < len(test_files()) / 4


def test_the_rem_page_runs_every_rem_test_though_none_names_its_style_sheet():
    tests = set(ci.selected(["connectonion/rem/reader_ui/styles/tokens.css"]))
    assert {test for test in test_files() if "/test_rem_" in test} <= tests


@pytest.mark.parametrize("path", [
    "connectonion/core/agent.py", "connectonion/environment.py", "connectonion/network/host/server.py",
    "tests/conftest.py", "pyproject.toml", ".github/workflows/tests.yml",
    "connectonion/" + "zq" * 4 + ".bin",   # a name that no test spells, this one included
])
def test_shared_code_and_unknown_files_run_everything(path):
    plan = ci.plan([path])
    assert plan["tests"] == [] and len(plan["shards"]) > 5   # [] is every file


def test_a_pull_request_runs_mac_and_windows_only_for_what_they_exercise():
    assert ci.plan(["connectonion/cli/browser_agent/daemon.py"])["native"] == ["3.12"]
    assert ci.plan(["connectonion/cli/commands/gdrive_commands.py"])["native"] == []


def test_a_deleted_test_and_a_page_of_docs_run_only_the_checks_of_the_repository():
    assert ci.selected(["tests/unit/test_gone.py", "docs/README.md"]) == sorted(ci.ALWAYS)


def test_main_runs_every_file_once_on_every_python():
    plan = ci.plan(None)
    assert plan["full"] and plan["cli"] and plan["lock"] and plan["native"] == ci.PYTHONS
    for python in ci.PYTHONS:
        shards = [shard(s["shard"], s["of"]) for s in plan["shards"] if s["python"] == python]
        assert sorted(sum(shards, [])) == test_files()


def test_every_file_the_plan_names_exists():
    assert {*ci.ALWAYS, *ci.CLI} <= set(test_files())
