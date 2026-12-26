"""Unit tests for `co skills link` — publishing bundled skills to Claude and Codex.

Tests cover:
- every bundled skill is linked into every target
- idempotence (re-running reports "already linked", does not duplicate)
- a directory the user owns is never silently destroyed
- --force replaces it
- a stale symlink pointing elsewhere is repointed
- every co command repairs a link a deleted install left broken, and only that
- the packaged skills all carry the frontmatter the tools read
"""

import os
import shutil
from pathlib import Path

import pytest

from connectonion.cli.commands import skills_commands
from connectonion.cli.commands.skills_commands import (
    BUNDLED_SKILLS,
    handle_skills_link,
    parse_frontmatter,
)


@pytest.fixture
def targets():
    """Both tools installed in the per-test HOME conftest provides."""
    roots = [root for _, root in skills_commands.link_targets()]
    for root in roots:
        root.parent.mkdir()
    return roots


def bundled_names():
    return sorted(d.name for d in BUNDLED_SKILLS.iterdir() if d.is_dir() and (d / "SKILL.md").exists())


class TestBundledSkills:
    """The skills that ship with the package."""

    def test_every_bundled_skill_has_frontmatter_name_and_description(self):
        """Both fields are what an agent matches on to decide to load the skill."""
        for name in bundled_names():
            fm = parse_frontmatter((BUNDLED_SKILLS / name / "SKILL.md").read_text(encoding="utf-8"))
            assert fm.get("name"), f"{name}: missing frontmatter name"
            assert fm.get("description"), f"{name}: missing frontmatter description"

    def test_every_bundled_skill_is_readable_as_yaml(self):
        import yaml

        for name in bundled_names():
            text = (BUNDLED_SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
            metadata = yaml.safe_load(text.split("---", 2)[1])
            assert metadata["name"] == name
            assert isinstance(metadata["description"], str) and metadata["description"]

    def test_frontmatter_name_matches_directory(self):
        for name in bundled_names():
            fm = parse_frontmatter((BUNDLED_SKILLS / name / "SKILL.md").read_text(encoding="utf-8"))
            assert fm["name"] == name

    def test_mail_and_drive_skill_ships(self):
        assert "co-mail-and-drive" in bundled_names()


class TestSkillsLink:

    def test_link_missing_never_replaces_a_user_directory(self, targets, tmp_path, monkeypatch, capsys):
        bundled = tmp_path / "bundled"
        source = bundled / "silver-fox"
        source.mkdir(parents=True)
        (source / "SKILL.md").write_text("Bundled instructions", encoding="utf-8")
        monkeypatch.setattr(skills_commands, "BUNDLED_SKILLS", bundled)
        mine = targets[0] / "silver-fox"
        mine.mkdir(parents=True)
        (mine / "SKILL.md").write_text("My own instructions", encoding="utf-8")
        inode = mine.stat().st_ino

        assert skills_commands.link_missing() == ["silver-fox"]

        assert mine.is_dir() and not mine.is_symlink()
        assert mine.stat().st_ino == inode
        assert (mine / "SKILL.md").read_text(encoding="utf-8") == "My own instructions"
        assert (targets[1] / "silver-fox" / "SKILL.md").read_text(encoding="utf-8") == "Bundled instructions"
        assert skills_commands.link_missing() == []
        assert capsys.readouterr().out == ""

    def test_links_every_skill_into_every_target(self, targets):
        handle_skills_link()

        for root in targets:
            for name in bundled_names():
                linked = root / name
                assert linked.exists(), f"{name} missing from {root}"
                assert (linked / "SKILL.md").exists()

    def test_brief_is_one_line_per_coding_agent_naming_what_it_kept(self, targets, capsys):
        """co init uses brief: a row per skill pushed the useful lines off the screen."""
        (targets[1] / bundled_names()[0]).mkdir(parents=True)          # one the user owns in codex
        handle_skills_link(brief=True)
        out = " ".join(capsys.readouterr().out.split())                  # rich wraps long paths
        n = len(bundled_names())
        assert out.startswith(f"✓ claude: {n} co skills in ")
        assert f"✓ codex: {n - 1} co skills in " in out and f"1 of your own kept: {bundled_names()[0]}" in out
        assert out.count("✓") == 2 and "Linking" not in out              # no per-skill table

    def test_is_idempotent(self, targets, capsys):
        handle_skills_link()
        capsys.readouterr()
        handle_skills_link()

        assert "already linked" in capsys.readouterr().out
        for root in targets:
            assert len(list(root.iterdir())) == len(bundled_names())

    def test_never_destroys_a_directory_the_user_owns(self, targets, capsys):
        """A real directory of that name is the user's own skill, not ours."""
        mine = targets[0] / "co-browser"
        mine.mkdir(parents=True)
        (mine / "SKILL.md").write_text("my own version")

        handle_skills_link()

        assert (mine / "SKILL.md").read_text() == "my own version"
        assert "skipped" in capsys.readouterr().out

    def test_force_replaces_a_user_directory(self, targets):
        mine = targets[0] / "co-browser"
        mine.mkdir(parents=True)
        (mine / "SKILL.md").write_text("my own version")

        handle_skills_link(force=True)

        assert (mine / "SKILL.md").read_text() != "my own version"

    @pytest.mark.skipif(os.name == "nt", reason="symlinks need privilege on Windows")
    @pytest.mark.skipif(os.name == "nt", reason="symlinks need privilege on Windows")
    def test_the_next_command_repairs_a_link_left_by_a_deleted_venv(self, targets, tmp_path, monkeypatch, capsys):
        """co init from a throwaway venv took the links; deleting the venv must not leave them broken (#2390)."""
        bundled = tmp_path / "bundled"
        source = bundled / "silver-fox"
        source.mkdir(parents=True)
        (source / "SKILL.md").write_text("Bundled instructions", encoding="utf-8")
        monkeypatch.setattr(skills_commands, "BUNDLED_SKILLS", bundled)
        venv_copy = tmp_path / "throwaway-venv/site-packages/connectonion/useful_skills/silver-fox"
        venv_copy.mkdir(parents=True)
        (venv_copy / "SKILL.md").write_text("venv instructions", encoding="utf-8")
        link = targets[0] / "silver-fox"
        link.parent.mkdir(parents=True)
        link.symlink_to(venv_copy, target_is_directory=True)
        shutil.rmtree(tmp_path / "throwaway-venv")

        assert skills_commands.link_missing() == ["silver-fox", "silver-fox"]

        assert (link / "SKILL.md").read_text(encoding="utf-8") == "Bundled instructions"
        assert capsys.readouterr().out == ""

    @pytest.mark.skipif(os.name == "nt", reason="symlinks need privilege on Windows")
    def test_every_command_repairs_only_broken_links(self, targets, tmp_path, monkeypatch, capsys):
        """The per-command check fixes what a deleted venv broke and nothing else (#2390)."""
        bundled = tmp_path / "bundled"
        for name in ("silver-fox", "amber-owl", "grey-heron", "red-kite"):
            (bundled / name).mkdir(parents=True)
            (bundled / name / "SKILL.md").write_text(f"# {name}\n", encoding="utf-8")
        monkeypatch.setattr(skills_commands, "BUNDLED_SKILLS", bundled)
        root = targets[0]
        root.mkdir(parents=True)
        venv_copy = tmp_path / "throwaway-venv/site-packages/connectonion/useful_skills/silver-fox"
        venv_copy.mkdir(parents=True)
        (root / "silver-fox").symlink_to(venv_copy, target_is_directory=True)
        shutil.rmtree(tmp_path / "throwaway-venv")
        live = tmp_path / "my-checkout" / "amber-owl"
        live.mkdir(parents=True)
        (live / "SKILL.md").write_text("mine", encoding="utf-8")
        (root / "amber-owl").symlink_to(live, target_is_directory=True)
        (root / "grey-heron").mkdir()
        (root / "grey-heron" / "SKILL.md").write_text("my own", encoding="utf-8")
        # red-kite is absent: the user may have removed it on purpose.

        assert skills_commands.repair_broken_links() == ["silver-fox"]

        assert (root / "silver-fox").resolve() == (bundled / "silver-fox").resolve()
        assert (root / "amber-owl").resolve() == live.resolve()
        assert not (root / "grey-heron").is_symlink()
        assert (root / "grey-heron" / "SKILL.md").read_text(encoding="utf-8") == "my own"
        assert not (root / "red-kite").exists() and not (root / "red-kite").is_symlink()
        assert not targets[1].exists()                       # nothing created in an empty tool
        assert skills_commands.repair_broken_links() == []
        assert capsys.readouterr().out == ""

    @pytest.mark.skipif(os.name == "nt", reason="symlinks need privilege on Windows")
    def test_any_co_command_repairs_a_link_left_by_a_deleted_venv(self, targets, tmp_path, monkeypatch):
        """Not only co init: the next command of any kind brings the skill back (#2390)."""
        from typer.testing import CliRunner
        from connectonion.cli.main import app

        bundled = tmp_path / "bundled"
        (bundled / "silver-fox").mkdir(parents=True)
        (bundled / "silver-fox" / "SKILL.md").write_text("# silver-fox\n", encoding="utf-8")
        monkeypatch.setattr(skills_commands, "BUNDLED_SKILLS", bundled)
        gone = tmp_path / "throwaway-venv" / "silver-fox"
        gone.mkdir(parents=True)
        link = targets[1] / "silver-fox"
        link.parent.mkdir(parents=True)
        link.symlink_to(gone, target_is_directory=True)
        shutil.rmtree(tmp_path / "throwaway-venv")

        result = CliRunner().invoke(app, ["skills", "--help"])

        assert result.exit_code == 0, result.output
        assert link.resolve() == (bundled / "silver-fox").resolve()

    @pytest.mark.skipif(os.name == "nt", reason="symlinks need privilege on Windows")
    def test_a_read_only_skills_folder_is_left_alone(self, targets, tmp_path, monkeypatch):
        """Codex's sandbox keeps ~/.codex read-only; the check must not fail there."""
        bundled = tmp_path / "bundled"
        (bundled / "silver-fox").mkdir(parents=True)
        (bundled / "silver-fox" / "SKILL.md").write_text("# silver-fox\n", encoding="utf-8")
        monkeypatch.setattr(skills_commands, "BUNDLED_SKILLS", bundled)
        root = targets[1]
        root.mkdir(parents=True)
        (root / "silver-fox").symlink_to(tmp_path / "gone", target_is_directory=True)
        monkeypatch.setattr(skills_commands, "writable", lambda path: False)

        assert skills_commands.repair_broken_links() == []
        assert (root / "silver-fox").is_symlink() and not (root / "silver-fox").exists()

    @pytest.mark.skipif(os.name == "nt", reason="symlinks need privilege on Windows")
    def test_a_link_the_system_refuses_to_rewrite_does_not_stop_the_command(self, targets, tmp_path, monkeypatch):
        """access() can say writable while the write is refused (a sandbox, a
        sticky shared folder). The repair runs before every command, so it must
        give up quietly rather than fail the command the person ran."""
        from typer.testing import CliRunner
        from connectonion.cli.main import app

        bundled = tmp_path / "bundled"
        for name in ("amber-owl", "silver-fox"):
            (bundled / name).mkdir(parents=True)
            (bundled / name / "SKILL.md").write_text(f"# {name}\n", encoding="utf-8")
        monkeypatch.setattr(skills_commands, "BUNDLED_SKILLS", bundled)
        root = targets[1]
        root.mkdir(parents=True)
        for name in ("amber-owl", "silver-fox"):
            (root / name).symlink_to(tmp_path / "gone" / name, target_is_directory=True)
        real = skills_commands._link_one

        def refused(source, target, force):
            if source.name == "amber-owl":
                raise PermissionError(1, "Operation not permitted", str(target))
            return real(source, target, force)
        monkeypatch.setattr(skills_commands, "_link_one", refused)

        assert skills_commands.repair_broken_links() == ["silver-fox"]
        assert (root / "silver-fox").resolve() == (bundled / "silver-fox").resolve()
        (root / "silver-fox").unlink()
        (root / "silver-fox").symlink_to(tmp_path / "gone" / "silver-fox", target_is_directory=True)

        result = CliRunner().invoke(app, ["skills", "--help"])

        assert result.exit_code == 0, result.output
        assert (root / "silver-fox").resolve() == (bundled / "silver-fox").resolve()

    def test_repairs_a_dangling_symlink_from_a_removed_install(self, targets, tmp_path):
        """An upgrade that moves the package must not leave a dangling link."""
        stale_source = tmp_path / "old-install" / "co-browser"
        stale_source.mkdir(parents=True)
        (stale_source / "SKILL.md").write_text("stale")
        link = targets[0] / "co-browser"
        link.parent.mkdir(parents=True)
        link.symlink_to(stale_source, target_is_directory=True)
        (stale_source / "SKILL.md").unlink()
        stale_source.rmdir()

        handle_skills_link()

        assert link.resolve() == (BUNDLED_SKILLS / "co-browser").resolve()

    @pytest.mark.skipif(os.name == "nt", reason="symlinks need privilege on Windows")
    def test_refreshes_a_bundled_link_even_when_the_old_install_still_exists(self, targets, tmp_path):
        previous = tmp_path / "old-install/site-packages/connectonion/useful_skills/co-browser"
        previous.mkdir(parents=True)
        (previous / "SKILL.md").write_text("old bundled instructions")
        link = targets[0] / "co-browser"
        link.parent.mkdir(parents=True)
        link.symlink_to(previous, target_is_directory=True)

        handle_skills_link()

        assert link.resolve() == (BUNDLED_SKILLS / "co-browser").resolve()
        assert (previous / "SKILL.md").read_text() == "old bundled instructions"

    def test_reports_both_targets(self, targets, capsys):
        handle_skills_link()

        output = capsys.readouterr().out
        assert "claude" in output
        assert "codex" in output


class TestCoBrowserSkillMatchesBehaviour:
    """The skill is what Claude Code and Codex actually read.

    It drifted once already: it told agents "a crashed agent's claim expires on
    its own; open your own tab rather than closing theirs" — the opposite of
    what the daemon now does once a declared window elapses. A skill that
    contradicts the tool is worse than no skill.
    """

    def _skill(self):
        return (BUNDLED_SKILLS / "co-browser" / "SKILL.md").read_text(encoding="utf-8")

    def test_teaches_declaring_how_long_the_tab_is_needed(self):
        text = self._skill()
        assert "--needs" in text

    def test_does_not_still_say_never_close_another_agents_tab(self):
        """True inside the declared window, wrong once it has passed."""
        text = self._skill()
        assert "rather than closing theirs" not in text
        assert "expires on its own" not in text

    def test_points_agents_at_the_board_before_they_act(self):
        text = self._skill()
        assert "tab ls" in text


def test_a_tool_that_is_not_installed_is_never_created(capsys):
    """co init runs this; creating ~/.codex would make Codex look installed."""
    claude = Path.home() / ".claude"
    claude.mkdir()
    handle_skills_link()
    assert (claude / "skills" / "co-browser" / "SKILL.md").exists()
    assert not (Path.home() / ".codex").exists()
    assert "no .codex, skipped" in capsys.readouterr().out


def test_discord_skill_ships_links_and_is_discoverable(targets):
    from typer.testing import CliRunner
    from connectonion.cli.main import app
    import json

    runner = CliRunner()
    assert "co-discord" in bundled_names()
    for _ in range(2):
        result = runner.invoke(app, ["skills", "link", "--only", "co-discord"])
        assert result.exit_code == 0, result.output
        assert "--force" not in result.stdout
    for root in targets:
        assert [p.name for p in root.iterdir()] == ["co-discord"]
        skill = (root / "co-discord" / "SKILL.md").read_text()
        assert "Discord" in parse_frontmatter(skill)["description"]
        assert "co discord inbox --dm" in skill
        assert "co discord receive" in skill
    found = runner.invoke(app, ["skills", "discover", "--no-save", "--json"])
    assert {s["source"] for s in json.loads(found.stdout)["skills"] if s["name"] == "co-discord"} == {"codex", "claude"}


def test_unknown_skill_selection_writes_nothing(targets):
    from typer.testing import CliRunner
    from connectonion.cli.main import app

    result = CliRunner().invoke(app, ["skills", "link", "--only", "../bad"])
    assert result.exit_code == 2
    assert all(not p.exists() for p in targets)


def test_copy_discord_uses_same_skill_as_link(tmp_path, monkeypatch):
    from connectonion.cli.commands.copy_commands import handle_copy

    monkeypatch.chdir(tmp_path)
    handle_copy(["co-discord"])
    source = BUNDLED_SKILLS / "co-discord" / "SKILL.md"
    assert (tmp_path / ".co/skills/co-discord/SKILL.md").read_bytes() == source.read_bytes()


def test_list_does_not_call_permission_warnings_broken_links(monkeypatch, capsys):
    from importlib import import_module

    skills = import_module("connectonion.useful_plugins.skills")

    monkeypatch.setattr(skills, "_discover_all_skills", lambda: [])
    monkeypatch.setattr(skills, "find_skill_problems", lambda: [
        ("claude-user", "demo", "Claude Code allowed-tools permissions are not auto-approved by ConnectOnion"),
        ("user", "missing", "broken symlink"),
    ])
    skills_commands.handle_skills_list()
    output = capsys.readouterr().out
    assert "2 skill warnings" in output
    assert "2 broken link" not in output
    assert "allowed-tools" in output and "broken symlink" in output
