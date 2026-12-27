"""What a change has to run: the jobs and the test files of .github/workflows/tests.yml.

    python scripts/ci_test_plan.py                # everything: main, a release
    python scripts/ci_test_plan.py BASE HEAD      # a pull request: only what its files can break

A pull request runs on one Python, with the tests that belong to the files it changes. Shared code, and any
file no rule below knows, runs everything, as main does after each merge. A release accepts only main's run
(.github/scripts/release_test_gate.py), so a test this leaves out is late by one merge, never skipped.
"""

import json
import math
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ci_test_shard import ROOT, test_files, weights  # noqa: E402

# Everything runs on these. One is enough for a pull request, and the oldest also refuses newer syntax.
PYTHONS = ["3.11", "3.12", "3.13"]
SHARD_WEIGHT = 400   # recorded seconds of tests in one job, which its four workers finish in under two minutes

# Shared by everything, so everything runs: the core, the network, and what tests themselves stand on.
SHARED = re.compile(r"connectonion/([^/]+\.py|core/.*|network/.*)|tests/(conftest\.py|.*_guard\.py|utils/.*)"
                    r"|pyproject\.toml|uv\.lock|pytest\.ini|scripts/ci_.*|\.github/workflows/tests\.yml")
# REM is one half of the suite and knows it: every one of its tests has rem in its name.
REM = re.compile(r"connectonion/(rem/.*|cli/commands/rem_.*|network/host/(rem_http|ws_router/rem)\.py)|tests/fixtures/rem_.*")
# Words, pictures and the other workflows. The tests that read them are in ALWAYS.
PROSE = re.compile(r"(docs|assets|\.github)/.*|[^/]+\.md")
# What the Windows and macOS jobs exercise: a change to one of these runs them too.
NATIVE = re.compile(r"connectonion/.*(browser|egress|transport|screen|mujoco|vault|lock|shell|background|project_cmd"
                    r"|init_commands|doctor|copy_commands).*|tests/.*(browser_daemon|transport|screen|mujoco|file_lock).*")
CLI_CODE = re.compile(r"connectonion/cli/.*")

# These read every command there is, so a change to any command can break them.
CLI = {f"tests/unit/{name}.py" for name in (
    "test_agent_index", "test_cli_discovery", "test_cli_help_contract", "test_cli_tips_name_real_commands",
    "test_every_command_has_a_next_step")}
# Checks of the repository itself: any change can break them, whatever file it is in.
ALWAYS = [f"tests/unit/{name}.py" for name in (
    "test_a_header_names_the_endpoint_the_code_calls",
    "test_a_typo_is_answered_once",
    "test_backend_url",
    "test_cli_templates",
    "test_dependencies_stop_before_a_breaking_major",
    "test_every_async_test_is_actually_a_test",
    "test_every_header_names_something_real",
    "test_guide_menu_matches_disk",
    "test_http_requests_are_bounded",
    "test_no_personal_identifiers",
    "test_packaging",
    "test_release_workflow",
    "test_the_docs_name_models_that_answer",
    "test_the_docstring_examples_are_real_calls",
    "test_the_release_checklist_names_real_files",
    "test_the_tested_by_pointers_resolve",
    "test_the_wheel_ships_only_public_docs",
)]


def tests_of(path: str, texts: dict[str, str]) -> set[str] | None:
    """The test files that belong to one changed file; None means all of them."""
    if re.fullmatch(r"tests/.*/test_[^/]*\.py", path):
        return {path} & texts.keys()   # not there: the change deletes it
    if REM.fullmatch(path):
        return {test for test in texts if "rem" in Path(test).stem.split("_")}
    if SHARED.fullmatch(path):
        return None
    if PROSE.fullmatch(path):
        return set()
    # Any other file belongs to the tests that say its name: gdrive_commands.py to those with "gdrive".
    file = Path(path)
    name = file.parent.name if file.stem in ("__init__", "SKILL") else file.stem
    name = name.removesuffix("_commands").removesuffix("_help").strip("_")
    word = re.compile(rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])", re.IGNORECASE)
    return {test for test, text in texts.items() if word.search(test) or word.search(text)} or None


def selected(paths: list[str]) -> list[str] | None:
    """The test files for a pull request that changes `paths`; None means everything."""
    texts = {test: (ROOT / test).read_text(encoding="utf-8") for test in test_files()}
    found = set(ALWAYS) | (CLI if _touches(CLI_CODE, paths) else set())
    for path in paths:
        tests = tests_of(path, texts)
        if tests is None:
            return None
        found |= tests
    return sorted(found)


def plan(paths: list[str] | None) -> dict:
    """The workflow's outputs. `paths` is None on main and in a release."""
    tests = None if paths is None else selected(paths)
    full = tests is None
    weight = weights()
    shards = math.ceil(sum(weight[test] for test in tests or weight) / SHARD_WEIGHT)
    return {
        "full": full,
        "tests": tests or [],   # [] is every file
        "shards": [{"python": python, "shard": shard, "of": shards}
                   for python in (PYTHONS if full else PYTHONS[:1]) for shard in range(1, shards + 1)],
        "cli": full or _touches(CLI_CODE, paths),
        "native": PYTHONS if full else ["3.12"] if _touches(NATIVE, paths) else [],
    }


def _touches(kind: re.Pattern, paths: list[str]) -> bool:
    return any(kind.fullmatch(path) for path in paths)


if __name__ == "__main__":
    changed = None
    if len(sys.argv) == 3:
        changed = subprocess.check_output(["git", "diff", "--name-only", "--no-renames", *sys.argv[1:]],
                                          cwd=ROOT, text=True).splitlines()
    for output, value in plan(changed).items():
        print(f"{output}={json.dumps(value)}")
