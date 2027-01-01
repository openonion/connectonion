"""`co rem` help is the agreed design (#1656), printed verbatim, and true to the code.

The pages were written and reviewed before the code, so the test runs in that
direction: every page in rem_help.md is what its command prints, every
command has a page, and every command and flag a page shows exists. A page
that names a flag the parser does not have is the failure #1643 exists to
stop -- an agent copies the example, and it does not run.
"""

import json
import re
import shlex

import pytest
from typer.main import get_command
from typer.testing import CliRunner

from connectonion.cli.commands.rem_help import NIGHT_STAGES, only_stage, pages
from connectonion.cli.main import app

runner = CliRunner()
REM = get_command(app).commands["rem"]
ROOT_COMMANDS = ["init", "map", "investigate", "catchup",
                 "open", "show", "search", "edit", "delete", "merge", "person", "reflect", "start", "stop", "status", "task", "bots",
                 "exec", "next", "submit", "policy",
                 "sources", "config", "upgrade", "logs", "morning", "doctor", "fleet", "devices"]
BY_HAND = ["import", "projects", "headlines", "privacy-migrate", "history", "review", "capture"]
OLD_NAMES = {"unfinished": "investigate", "people": "search --in people --aliases", "daily": "sync",
             "subscriptions": "sources", "subscribe": "sources add", "unsubscribe": "sources remove",
             "route": "config set", "usage": "logs --usage",
             "list": "search", "decisions": "search --in decisions", "reflections": "reflect",
             "scan": "map people --scan", "map-skills": "map skills", "backfill": "map topics", "stub": "investigate KIND NAME --email ADDRESS",
             "models": "config models",
             "deepen": "investigate all --deepen", "enrich": "investigate KIND NAME --enrich",
             "muse": "investigate KIND NAME --insights",
             **{stage: f"catchup --only {stage}" for stage in NIGHT_STAGES}}


def resolve(words):
    """The click command a `co rem ...` word list reaches, and the words left over."""
    stage, own = only_stage(list(words))
    command, rest = REM, [stage, *own] if stage else list(words)
    while rest and hasattr(command, "commands") and rest[0] in command.commands:
        command = command.commands[rest.pop(0)]
    return command, rest


def help_of(words):
    return runner.invoke(app, ["rem", *words, "--help"], terminal_width=200).stdout


def test_rem_init_options_document_repeatable_mail_selection():
    options = help_of(["init"]).split("Options:", 1)[1].split("Output:", 1)[0]
    line = next((line for line in options.splitlines() if "--mail " in line), "")
    assert "gmail|outlook" in line
    assert "repeatable" in line
    assert "consent" in options and "subscribe" in options


def test_rem_start_and_init_help_match_terminal_no_prompt_behavior():
    assert 'diff' in help_of(['start'])
    assert 'without prompting' in help_of(['start'])
    assert 'pauses at the estimate' not in help_of(['init'])
    assert 'estimate pause unless' not in help_of([])


@pytest.mark.parametrize("name", sorted(pages()))
def test_every_page_is_what_its_command_prints(name):
    words = name.split()[2:]
    assert help_of(words).rstrip("\n") == pages()[name].rstrip("\n")


def test_every_command_and_subcommand_has_a_page():
    names = set(pages())
    for command in [*ROOT_COMMANDS, *BY_HAND, "config models", *(f"catchup --only {stage}" for stage in NIGHT_STAGES)]:
        assert f"co rem {command}" in names, command
    for group in ("task", "sources", "config", "projects", "import", "policy", "fleet", "devices"):
        for sub, command in REM.commands[group].commands.items():
            if command.help.startswith("Old name for"):  # it works and says the new one, and has no page (#4165)
                continue
            assert f"co rem {group} {sub}" in names, (group, sub)


def test_config_help_describes_speed_default_and_override():
    # Unattended nights default to the standard tier (#3099).
    assert "speed                          standard (default) | fast: Codex's Fast (priority) tier" in pages()["co rem config"]


def test_every_command_is_on_the_root_page_or_is_an_old_name():
    """Nothing is hidden (`co commands` lists all of it, #1643); the root page
    lists the everyday ones first, then those run by hand, and the rest say what replaced them."""
    listed = re.findall(r"^  ([a-z][a-z-]*)\s{2,}\S", pages()["co rem"], re.M)
    assert listed == [*ROOT_COMMANDS, *BY_HAND]
    assert set(REM.commands) == {*ROOT_COMMANDS, *BY_HAND, "advanced", "propose", *OLD_NAMES, "sync"}
    assert runner.invoke(app, ["rem", "advanced"]).stdout == help_of([])
    assert "until 1.9.0" not in help_of([])
    assert REM.commands["sync"].help.startswith("Collect, then investigate what is unfinished;")
    assert "co rem catchup --only collect for new material only, co rem catchup for a whole day" in help_of(["sync"])
    for old, new in OLD_NAMES.items():
        assert REM.commands[old].help.startswith(f"Old name for `co rem {new.split(' --')[0]}"), old
    for name in [*ROOT_COMMANDS, *BY_HAND]:
        assert REM.commands[name].help and "\n" not in REM.commands[name].help, name


def _commands_in(text):
    """Every `co rem ...` a page asks the reader to type, placeholders dropped."""
    for line in text.splitlines():
        for found in re.findall(r"co rem(?: [^()\[\]|`]*)?", line):
            words = [w.rstrip(",.;") for w in shlex.split(found.replace("...", "").replace("\\", ""))[2:]]
            yield line, [w for w in words if not re.fullmatch(r"[A-Z][A-Z_]*|<[^>]+>", w)]


@pytest.mark.parametrize("name", sorted(pages()))
def test_every_command_and_flag_on_a_page_exists(name):
    for line, words in _commands_in(pages()[name]):
        command, rest = resolve(words)
        options = {"--help", "--json"} | {opt for param in command.params for opt in (*param.opts, *param.secondary_opts)}
        for word in rest:
            if word.startswith("--"):
                assert word.split("=")[0] in options, f"{name}: {word} in: {line.strip()}"


@pytest.mark.parametrize("name", sorted(set(pages()) - {"co rem"}))
def test_every_leaf_names_its_way_back(name):
    back = re.search(r"^Back:\s+(co rem[^\n]*?)(?: --help)?$", pages()[name], re.M)
    assert back, name
    parent = back.group(1).strip()
    assert parent in pages(), (name, parent)


def test_help_never_runs_the_command(tmp_path, monkeypatch):
    monkeypatch.setattr("connectonion.rem.investigate.investigate", lambda *a, **k: pytest.fail("model called"))
    result = runner.invoke(app, ["rem", "--root", str(tmp_path), "investigate", "people", "--help"])
    assert result.exit_code == 0 and result.stdout.startswith("co rem investigate —")
    assert not (tmp_path / ".state").exists()


# enrich, muse and stub name the page they were given: tests/e2e/cli/test_rem_investigate_modes.py.
@pytest.mark.parametrize("old,new", sorted((old, new) for old, new in OLD_NAMES.items() if old not in ("enrich", "muse", "stub")))
def test_an_old_name_still_works_and_says_its_new_name(tmp_path, old, new, monkeypatch):
    if old == "models":
        # This checks the alias, independently of providers installed on the test machine.
        from connectonion import model_providers
        monkeypatch.setattr(model_providers, "state", lambda provider, timeout:
                            model_providers.ProviderState(provider, "offline", False, False))
        monkeypatch.setattr("connectonion.rem.models._codex_catalogue", lambda: [])
        monkeypatch.setattr("connectonion.rem.quota.read", lambda config: {})
    args = {"subscribe": ["codex"], "unsubscribe": ["codex"], "backfill": ["topics", "--dry-run"],
            "map-skills": ["--skills-dir", str(tmp_path / "none")]}.get(old, [])
    result = runner.invoke(app, ["rem", "--root", str(tmp_path), old, *args])
    if old == "models":
        assert result.exit_code == 0, result.output
    assert "works until" not in result.stderr
    assert "works until" not in help_of([old])
    assert f"is now `co rem --root {tmp_path} {new.split(' --')[0]}" in result.stderr \
        or f"is now `co rem --root {tmp_path} {new}" in result.stderr, result.stderr


def test_a_wrapper_sees_its_own_name_in_help(monkeypatch):
    monkeypatch.setenv("CO_REM_PROGRAM", "remi")
    output = help_of(["investigate"])
    assert output.startswith("remi investigate —") and "co rem" not in output


def test_day_stage_groups_are_in_order_and_machinery_is_apart():
    text = help_of([])
    headings = ["Investigate — fill pages from originals",
                "Run the night's work now", "Background machinery"]
    assert [text.index(heading) for heading in headings] == sorted(text.index(heading) for heading in headings)
    machinery = text.split("Background machinery\n")[1].split("What may go out\n")[0]
    assert re.findall(r"^  ([a-z-]+)\s{2,}", machinery, re.M) == ['exec', 'next', 'submit']
    verbs = [name for name in REM.commands if name in ROOT_COMMANDS and name not in ('task', 'bots', 'policy', 'sources', 'config')]
    assert verbs == [name for name in ROOT_COMMANDS if name in verbs]


def test_stage_verbs_are_real_commands_and_decisions_has_no_write():
    text = help_of([])
    for heading, verb in [('Investigate —', 'investigate'),
                          ("Run the night's work now", 'catchup')]:
        section = text.split(heading, 1)[1].split('\n', 1)[1]
        assert re.match(rf'  {verb}\s{{2,}}', section)
    assert 'alias' not in help_of(['catchup', '--only', 'abstract'])
    assert 'one batch, not until caught up' in help_of(['catchup', '--only', 'collect'])
    assert 'Those reads are outside the extraction batch; --source scopes only that batch.' in help_of(['catchup', '--only', 'collect'])


@pytest.mark.parametrize("stage", NIGHT_STAGES)
def test_one_stage_of_the_night_prints_its_own_page_under_both_names(stage):
    """#4165: four commands became `catchup --only STAGE`; the old name shows the page that teaches the new one."""
    page = help_of(["catchup", "--only", stage])
    assert page == help_of(["catchup", f"--only={stage}"]) == help_of([stage])
    assert f"co rem catchup --only {stage}" in page
    assert not re.search(rf"co rem {stage}\b", "\n".join(pages().values()))
    assert f"--only {stage} " in help_of(["catchup"])


def test_one_stage_runs_as_its_old_name_did_and_only_the_old_name_says_so(tmp_path, monkeypatch):
    calls = []

    def batch(*args, **kwargs):
        calls.append(kwargs)
        return {"id": "batch", "items": 0, "changed": [], "outcome": "completed"}

    monkeypatch.setattr("connectonion.rem.service.run_sync", batch)
    root = ["rem", "--root", str(tmp_path), "--json"]
    new = runner.invoke(app, [*root, "catchup", "--only", "collect", "--source", "gmail", "--dry-run"])
    old = runner.invoke(app, [*root, "collect", "--source", "gmail", "--dry-run"])
    assert new.exit_code == old.exit_code == 0, new.output + old.output
    assert [(row["source"], row["dry_run"]) for row in calls] == [("gmail", True)] * 2
    assert new.stdout == old.stdout
    assert json.loads(new.stdout)["next"] == f"co rem --root {tmp_path} catchup --only collect --source gmail"
    assert "is now" not in new.stderr
    assert f"`co rem collect` is now `co rem --root {tmp_path} catchup --only collect`" in old.stderr


@pytest.mark.parametrize("words", [["--only", "sleep"], ["--only", "investigate"], ["--only", "deepen", "--nights", "2"]])
def test_a_stage_catchup_cannot_run_alone_is_refused_before_any_work(tmp_path, monkeypatch, words):
    monkeypatch.setattr("connectonion.rem.catchup.run", lambda *a, **k: pytest.fail("a night ran"))
    result = runner.invoke(app, ["rem", "--root", str(tmp_path), "catchup", *words])
    assert result.exit_code == 2
    said = " ".join(re.sub(r"[│╭╰─╮╯]", " ", re.sub(r"\x1b\[[0-9;]*m", "", result.output)).split())
    assert "--only takes collect, abstract, translate or tag" in said and "co rem investigate" in said


def test_fleet_is_reachable_and_passes_the_cli_audit():
    from connectonion.cli.audit import Page, check, listed_commands, pages as walk

    help_pages = pages()
    assert "fleet" in listed_commands(help_pages["co rem"])
    found = walk(["co", "rem", "fleet"], runner=lambda path: Page(0, help_pages[" ".join(path)]))
    expected = {"co rem fleet", *(f"co rem fleet {name}" for name in REM.commands["fleet"].commands)}
    assert set(found) == expected
    assert not [finding for path, page in found.items() for finding in check(path, page, found)]


def test_search_without_words_lists_what_list_did_and_covers_decisions(tmp_path):
    """#4165: list, decisions and reflections became search and reflect; the old names print the same data."""
    from connectonion.rem.files import Notebook
    book = Notebook(tmp_path)
    book.write("decisions/keep-receipts.md", "# Keep receipts\n\n“Keep receipts.” [1]\n\n## Sources\n- [1] codex:fixture:7\n")
    book.write("notes/other.md", "# Other\n\nKeep receipts here too.\n")

    def data(*words):
        result = runner.invoke(app, ["rem", "--root", str(tmp_path), "--json", *words])
        assert result.exit_code == 0, result.output
        return json.loads(result.stdout)["data"], result.stderr

    assert data("search")[0] == {"decisions": 1, "notes": 1} == data("list")[0]
    assert data("search", "--in", "decisions")[0] == ["decisions/keep-receipts.md"] == data("list", "decisions")[0]
    assert {row["record"] for row in data("search", "keep receipts", "--in", "decisions")[0]} == {"decisions/keep-receipts.md"}
    assert f"search --in decisions`" in data("list", "decisions")[1] and data("search")[1] == ""
    assert data("reflect")[0] == [] == data("reflections")[0]
    assert "co rem --root" in data("reflections", "notes/other.md")[1]


@pytest.mark.parametrize("words, said", [
    (["search", "Avery", "--aliases"], "--aliases lists people and takes no words"),
    (["reflect", "notes/other.md", "It moved"], "A statement needs --author and --basis"),
    (["reflect", "notes/other.md", "--author", "user"], "go with a STATEMENT"),
])
def test_search_and_reflect_refuse_options_that_do_not_fit(tmp_path, words, said):
    result = runner.invoke(app, ["rem", "--root", str(tmp_path), *words])
    text = " ".join(re.sub(r"[│╭╰─╮╯]", " ", re.sub(r"\x1b\[[0-9;]*m", "", result.output)).split())
    assert result.exit_code != 0 and said in text, text


@pytest.mark.parametrize("words", [["map", "people", "--skills-dir", "x"], ["map", "people", "--days", "30"],
                                   ["map", "skills", "--source", "gmail"], ["map", "people", "--scan", "--dry-run"],
                                   ["map", "orgs", "--propose"]])
def test_map_refuses_an_option_of_another_kind_before_reading_anything(tmp_path, words):
    """#4165: scan, map-skills and backfill became map; an option that would be ignored is an error."""
    result = runner.invoke(app, ["rem", "--root", str(tmp_path / "none"), *words])
    assert result.exit_code == 2 and "does not fit here" in " ".join(result.output.split())
    assert not (tmp_path / "none").exists()


@pytest.mark.parametrize("words", [["search", "--in", "notes"], ["status"], ["task", "status"], ["catchup", "--only", "tag", "--dry-run"],
                                   ["investigate", "people", "--list"]])
def test_json_works_before_and_after_any_command(tmp_path, words):
    """#4165, #4151: an agent types the flag last, and got a usage error."""
    from connectonion.rem.config import prepare
    from connectonion.rem.files import Notebook
    prepare(tmp_path)
    Notebook(tmp_path).write("notes/a.md", "# A\n")
    root = ["rem", "--root", str(tmp_path)]
    first, last = runner.invoke(app, [*root, "--json", *words]), runner.invoke(app, [*root, *words, "--json"])
    assert first.exit_code == last.exit_code, last.output
    assert json.loads(first.stdout).keys() == json.loads(last.stdout).keys() == {"ok", "data", "next"}


def test_json_after_a_command_leaves_values_and_literal_words_alone():
    from connectonion.cli.commands.rem_help import json_first
    assert json_first(REM, ["search", "x", "--in", "--json"]) == ["search", "x", "--in", "--json"]
    assert json_first(REM, ["search", "--", "--json"]) == ["search", "--", "--json"]
    assert json_first(REM, ["--root", "search", "status", "--json"]) == ["--json", "--root", "search", "status"]
    assert json_first(REM, ["config", "models", "--json"]) == ["config", "models", "--json"]
    assert json_first(REM, ["catchup", "--only", "tag", "--json"]) == ["--json", "catchup", "--only", "tag"]
