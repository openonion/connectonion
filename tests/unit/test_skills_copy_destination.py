"""Which directory `co skills copy` writes to, and why it decides everything.

`~/.co/skills` is the operator's library and does not travel — `co skills list`
marks it `Deploys ✗`. Only a project's `.co/skills` reaches a server. Every
deploy printed "move one into .co/skills/ to ship it" and no command did that,
so the operator was left to `cp -R` by hand. openonion/connectonion#408
"""

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from connectonion.cli.commands import skills_commands as sc


@pytest.fixture
def discovered(tmp_path, monkeypatch):
    """One skill in the index, living outside any project."""
    library = tmp_path / "library" / "greeter"
    library.mkdir(parents=True)
    (library / "SKILL.md").write_text("---\nname: greeter\n---\n\nhello\n")
    (library / "helper.py").write_text("print('shipped too')\n")

    index = {"skills": [{"name": "greeter", "source": "claude",
                         "path": str(library / "SKILL.md")}]}
    monkeypatch.setattr(sc, "_load_index", lambda: index)
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(tmp_path / "user-tier"))
    monkeypatch.chdir(tmp_path / "project")
    return tmp_path


@pytest.fixture(autouse=True)
def project_dir(tmp_path):
    (tmp_path / "project").mkdir(parents=True, exist_ok=True)


class TestCopyingIntoTheProject:
    def test_to_project_lands_in_the_tier_that_deploys(self, discovered):
        sc.handle_skills_copy(["greeter"], to_project=True)

        assert (Path.cwd() / ".co" / "skills" / "greeter" / "SKILL.md").exists()

    def test_the_skills_own_files_come_with_it(self, discovered):
        """A skill is a directory, not a single markdown file."""
        sc.handle_skills_copy(["greeter"], to_project=True)

        assert (Path.cwd() / ".co" / "skills" / "greeter" / "helper.py").exists()

    def test_without_the_flag_it_still_goes_to_the_user_library(self, discovered):
        sc.handle_skills_copy(["greeter"])

        assert (sc.user_skills_dir() / "greeter" / "SKILL.md").exists()
        assert not (Path.cwd() / ".co" / "skills" / "greeter").exists()

    def test_all_respects_the_destination_too(self, discovered):
        sc.handle_skills_copy([], all_=True, to_project=True)

        assert (Path.cwd() / ".co" / "skills" / "greeter" / "SKILL.md").exists()


class TestASkillThatIsNotThere:
    """The index is a snapshot; a skill deleted since it was made crashed the copy."""

    @pytest.fixture
    def one_deleted(self, discovered):
        index = sc._load_index()
        gone = {"source": "claude", "path": str(discovered / "library" / "gone" / "SKILL.md")}
        index["skills"][:0] = [{**gone, "name": "gone"}, {**gone, "name": "greeter", "source": "kiro"}]

    def test_all_copies_what_is_still_there(self, one_deleted):
        sc.handle_skills_copy([], all_=True)

        assert [d.name for d in sc.user_skills_dir().iterdir()] == ["greeter"]

    @pytest.mark.parametrize("missing", ["gone", "nosuch"])
    def test_by_name_it_fails_after_copying_the_rest(self, one_deleted, capsys, missing):
        with pytest.raises(SystemExit) as stopped:
            sc.handle_skills_copy([missing, "greeter"])

        assert stopped.value.code == 1
        assert f"Not found: {missing}" in capsys.readouterr().out
        assert (sc.user_skills_dir() / "greeter" / "SKILL.md").exists()
