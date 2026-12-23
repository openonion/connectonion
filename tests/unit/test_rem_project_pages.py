"""Project pages from the user's own coding messages (#1943, stage 2).

Synthetic Codex rollouts and Claude Code transcripts in the shapes the source
parsers read (tests/unit/test_rem_source.py); never the operator's store.
"""

import json
import os
import re
import stat
import subprocess
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from connectonion.rem import project_material, project_pages
from connectonion.rem.config import LEVEL_MODELS, default_config, prepare
from connectonion.rem.files import Notebook, RemError
from connectonion.rem.project_material import extract, mark_written, page_state, stored
from connectonion.rem.project_pages import PROMPT_CHARS, queue, write_page, write_pages

NOW = datetime.now(timezone.utc)


def ago(days: float) -> str:
    return (NOW - timedelta(days=days)).isoformat().replace("+00:00", "Z")


def codex(path: Path, cwd: str, rows, *, session="", originator="codex_cli_rs"):
    """rows: (role, text, days_ago[, extra payload keys])."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [{"type": "session_meta", "payload": {"id": session or path.stem, "cwd": cwd, "originator": originator}}]
    for role, text, days, *extra in rows:
        payload = {"type": "message", "role": role, "content": [{"type": "input_text", "text": text}]}
        payload.update(extra[0] if extra else {})
        lines.append({"timestamp": ago(days), "type": "response_item", "payload": payload})
    # A second call appends to the same session, as a running session does.
    if path.exists():
        lines = lines[1:]
    with path.open("a") as handle:
        handle.write("".join(json.dumps(row) + "\n" for row in lines))


def claude(path: Path, cwd: str, rows, *, session="sess-1"):
    """rows: (type, content, days_ago, extra)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps({"type": "file-history-snapshot", "messageId": "m0", "snapshot": {}})]
    for index, (kind, content, days, extra) in enumerate(rows):
        lines.append(json.dumps({"type": kind, "timestamp": ago(days), "cwd": cwd, "sessionId": session,
                                 "uuid": f"u{index}", "userType": "external",
                                 "message": {"role": kind, "content": content}, **extra}))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture
def world(tmp_path, monkeypatch):
    # The suite can run long after collection (or across a host sleep/clock jump).
    # Generate relative source times against this test, not the module import.
    monkeypatch.setitem(globals(), "NOW", datetime.now(timezone.utc))
    root = tmp_path / "rem"
    prepare(root)
    notebook = Notebook(root)
    notebook.stub_project("projects/tide.md", "tide", ["/work/tide"], sessions=2, first_seen="2026-09-01",
                          last_seen="2026-09-29")
    notebook.stub_project("projects/tide-docs.md", "tide-docs", ["/work/tide/docs"])
    notebook.stub_project("projects/old-bot.md", "old-bot", ["/work/old-bot"])
    codex_root, claude_root = tmp_path / "codex", tmp_path / "claude"
    subs = {"codex": {"kind": "codex", "root": str(codex_root), "enabled": True},
            "claude-code": {"kind": "claude-code", "root": str(claude_root), "enabled": True}}
    return types.SimpleNamespace(root=root, notebook=notebook, codex=codex_root, claude=claude_root, subs=subs)


def test_only_what_the_user_typed_is_kept_and_filed_under_its_page(world):
    codex(world.codex / "2026/09/20/rollout-a.jsonl", "/work/tide", [
        ("user", "Tide should warn surfers when the swell passes 2m.", 3),
        ("assistant", "Added the swell check.", 3),
        ("user", "<environment_context>cwd /work/tide</environment_context>", 3),
        ("user", "injected", 3, {"id": "x", "internal_chat_message_metadata_passthrough": {}}),
    ])
    claude(world.claude / "-work-tide-docs/s.jsonl", "/work/tide/docs/site", [
        ("user", "Write the docs landing page in plain English.", 2, {}),
        ("user", [{"type": "tool_result", "tool_use_id": "t", "content": "42 passed"}], 2, {}),
        ("user", "You are one finder angle in a review", 2, {"isSidechain": True}),
        ("assistant", [{"type": "text", "text": "Done."}], 2, {}),
    ])
    codex(world.codex / "2026/08/01/rollout-w.jsonl", "/work/nowhere", [("user", "an old folder with no page", 40)])
    codex(world.codex / "2026/09/21/rollout-t.jsonl", "/tmp/scratch", [("user", "scratch", 1)])
    codex(world.codex / "2026/09/21/rollout-o.jsonl", "/work/tide", [("user", "notebook run", 1)],
          originator="co_rem")

    report = extract(world.root, world.subs)

    assert [m["text"] for m in stored(world.root, "projects/tide.md")] == [
        "Tide should warn surfers when the swell passes 2m."]
    # The deepest listed folder wins: /work/tide/docs/site belongs to tide-docs, not tide.
    assert [m["text"] for m in stored(world.root, "projects/tide-docs.md")] == [
        "Write the docs landing page in plain English."]
    assert stored(world.root, "projects/old-bot.md") == []
    assert [row["path"] for row in report["unmapped"]] == ["/work/nowhere"]
    assert report["excluded"] == {"temporary execution directory": 1}
    material = (world.root / ".state/projects/tide/messages.md").read_text()
    assert material.startswith("### codex:rollout-a:") and "Added the swell check" not in material
    # The report is counts and paths, never what was said.
    assert "swell" not in json.dumps(report)


@pytest.mark.parametrize('lock_held', [False, True])
def test_full_project_refresh_reindexes_older_insertions_before_source_read(world, lock_held):
    from contextlib import nullcontext
    from connectonion.rem import store
    from connectonion.rem.files import maintenance_lock
    from connectonion.rem.reader_model import cited_context
    path = world.codex / 'rollout-index.jsonl'
    codex(path, '/work/tide', [('user', 'Original cited request.', 1)])
    extract(world.root, world.subs, full=True)
    store.refresh(world.root)
    source = stored(world.root, 'projects/tide.md')[0]['source']
    codex(path, '/work/tide', [('user', 'Earlier newly recovered request.', 2)])
    with maintenance_lock(world.root) if lock_held else nullcontext():
        report = extract(world.root, world.subs, full=True, lock_held=lock_held)
    assert cited_context(world.root, [{'text': '- [1] ' + source}])[source]['excerpt'] == 'Original cited request.'
    assert 'sessions' in report['store']['rebuilt']


def test_the_material_is_private(world):
    codex(world.codex / "2026/09/20/rollout-a.jsonl", "/work/tide", [("user", "private words", 1)])
    extract(world.root, world.subs)
    folder = world.root / ".state/projects/tide"
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert stat.S_IMODE((world.root / ".state/projects").stat().st_mode) == 0o700
    for name in ("messages.md", "messages.jsonl", "state.json"):
        assert stat.S_IMODE((folder / name).stat().st_mode) == 0o600, name


def test_a_key_shaped_string_never_reaches_the_disk(world):
    codex(world.codex / "2026/09/20/rollout-a.jsonl", "/work/tide",
          [("user", "use sk-live-51Hq8ZzExampleSecretKey0042 for the test account", 1)])
    extract(world.root, world.subs)
    for name in ("messages.md", "messages.jsonl"):
        text = (world.root / ".state/projects/tide" / name).read_text()
        assert "sk-live" not in text and project_material.REDACTED in text


def test_a_later_extraction_reads_only_what_is_new_and_counts_nothing_twice(world, monkeypatch):
    file = world.codex / "2026/09/20/rollout-a.jsonl"
    codex(file, "/work/tide", [("user", "first", 2)])
    extract(world.root, world.subs)
    codex(file, "/work/tide", [("user", "second", 0.01)])
    report = extract(world.root, world.subs)
    assert [m["text"] for m in stored(world.root, "projects/tide.md")] == ["first", "second"]
    assert next(p for p in report["pages"] if p["record"] == "projects/tide.md")["added"] == 1
    # The second pass started at the first one's time, less the overlap -- not 180 days back.
    first_pass = datetime.fromisoformat(report["since"])
    assert NOW - first_pass < timedelta(hours=2)
    # A re-read of the same lines adds nothing.
    assert next(p for p in extract(world.root, world.subs, full=True)["pages"]
                if p["record"] == "projects/tide.md")["messages"] == 2


def test_since_limits_the_read_to_messages_after_it(world):
    codex(world.codex / "2026/09/20/rollout-a.jsonl", "/work/tide", [("user", "old", 30), ("user", "new", 1)])
    extract(world.root, world.subs, since=NOW - timedelta(days=7))
    assert [m["text"] for m in stored(world.root, "projects/tide.md")] == ["new"]


def test_stored_material_keeps_the_newest_within_its_cap(world, monkeypatch):
    monkeypatch.setattr(project_material, "MAX_STORED_CHARS", 25)
    codex(world.codex / "2026/09/20/rollout-a.jsonl", "/work/tide",
          [("user", "a" * 10, 3), ("user", "b" * 10, 2), ("user", "c" * 10, 1)])
    extract(world.root, world.subs)
    assert [m["text"][0] for m in stored(world.root, "projects/tide.md")] == ["b", "c"]
    assert page_state(world.root, "projects/tide.md")["dropped_older"] == 1


def test_recent_projects_come_first_then_older_ones_newest_first(world):
    codex(world.codex / "2026/09/20/rollout-a.jsonl", "/work/tide", [("user", "tide work", 5)])
    codex(world.codex / "2026/09/20/rollout-b.jsonl", "/work/tide/docs", [("user", "docs work", 1)])
    codex(world.codex / "2026/08/01/rollout-c.jsonl", "/work/old-bot", [("user", "bot work", 40)])
    extract(world.root, world.subs)
    rows = queue(world.root, now=NOW)
    assert [(r["record"], r["recent"], r["mode"]) for r in rows] == [
        ("projects/tide-docs.md", True, "first"), ("projects/tide.md", True, "first"),
        ("projects/old-bot.md", False, "first")]
    assert [r["record"] for r in queue(world.root, recent_days=60, now=NOW)][-1] == "projects/old-bot.md"


def test_a_written_page_waits_for_new_messages_and_then_gets_only_those(world):
    file = world.codex / "2026/09/20/rollout-a.jsonl"
    codex(file, "/work/tide", [("user", "first", 2)])
    extract(world.root, world.subs)
    mark_written(world.root, "projects/tide.md", stored(world.root, "projects/tide.md")[-1]["timestamp"])
    assert "projects/tide.md" not in [r["record"] for r in queue(world.root)]
    codex(file, "/work/tide", [("user", "second", 0.01)])
    extract(world.root, world.subs)
    row = next(r for r in queue(world.root) if r["record"] == "projects/tide.md")
    assert (row["mode"], row["new_messages"]) == ("update", 1)
    items, _ = project_pages.material(world.root, "projects/tide.md")
    assert [i["text"] for i in items if i["role"] == "user"] == ["second"]
    assert "This is an update" in items[1]["text"]


def test_a_small_update_does_not_hide_older_inputs_omitted_from_the_page(world):
    record = "projects/tide.md"
    mark_written(world.root, record, "2026-09-20T00:00:00+00:00", inputs_read=3, inputs_available=5)
    mark_written(world.root, record, "2026-09-21T00:00:00+00:00", inputs_read=1, inputs_available=1)
    assert page_state(world.root, record)["last_page_coverage"] == {
        "inputs_read": 3, "inputs_available": 5, "scope": "queued"}


def test_one_call_carries_the_newest_messages_that_fit_and_says_what_it_left_out(world, monkeypatch):
    monkeypatch.setattr(project_pages, "PROMPT_CHARS", 25)
    codex(world.codex / "2026/09/20/rollout-a.jsonl", "/work/tide",
          [("user", "a" * 10, 3), ("user", "b" * 10, 2), ("user", "c" * 10, 1)])
    extract(world.root, world.subs)
    items, through = project_pages.material(world.root, "projects/tide.md")
    assert [i["text"][0] for i in items if i["role"] == "user"] == ["b", "c"]
    assert "1 older messages did not fit" in items[1]["text"]
    assert through == stored(world.root, "projects/tide.md")[-1]["timestamp"]
    assert PROMPT_CHARS == 60_000  # the documented cap


def test_first_write_has_bounded_citable_checkout_evidence_without_secret_files(tmp_path, monkeypatch):
    monkeypatch.setattr(project_material, "project_exclusion", lambda path: "")
    repo = tmp_path / "tide"
    repo.mkdir()
    (repo / "README.md").write_text("# Tide\nWarn surfers when the swell rises.\n"
                                    "Example key sk-live-51Hq8ZzExampleSecretKey0042\n")
    (repo / "pyproject.toml").write_text('[project]\nname = "tide"\nversion = "0.2.0"\n')
    (repo / ".env").write_text("PRIVATE_PASSWORD=never-read-this")
    workflows = repo / ".github/workflows"
    workflows.mkdir(parents=True)
    (workflows / "seo-gate.yml").write_text("name: SEO\njobs:\n  check:\n    steps:\n      - run: node scripts/check-seo.mjs\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "README.md", "pyproject.toml", ".github/workflows/seo-gate.yml"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.org",
                    "commit", "-qm", "Add swell warning prototype"], check=True)
    root = tmp_path / "rem"
    prepare(root)
    Notebook(root).stub_project("projects/tide.md", "Tide", [str(repo)])
    source = tmp_path / "codex" / "2026/10/02/rollout-a.jsonl"
    codex(source, str(repo), [("user", "Did the swell warning ship? Check SEO in CI/CD.", 1)])
    extract(root, {"codex": {"kind": "codex", "root": str(tmp_path / "codex"), "enabled": True}})

    items, _ = project_pages.material(root, "projects/tide.md")
    files = [item for item in items if item["role"] == "project-file"]
    assert any(item["origin"].endswith(":pyproject.toml") for item in files)
    assert all(item["source"].startswith("project-source:") for item in files)
    assert any(item["role"] == "readme" and "Warn surfers" in item["text"] for item in items)
    assert all(item["source"] and len(item["text"]) <= 2_100 for item in files)
    assert any(item["role"] == "checkout-state" for item in items)
    assert any(item["role"] == "recent-commits" and "Add swell warning prototype" in item["text"]
               for item in items)
    assert "never-read-this" not in json.dumps(items)
    assert "sk-live" not in json.dumps(items)
    assert any(item.get("origin", "").endswith(":.github/workflows/seo-gate.yml") for item in items)
    assert sum(len(item["text"]) for item in items if item["source"].startswith("project-source:")) <= project_pages.REPOSITORY_EVIDENCE_CHARS
    packet = project_pages._repository_evidence(Notebook(root).read("projects/tide.md"), NOW.isoformat(), NOW.isoformat())
    assert not any(".github/workflows" in item["source"] for item in packet)
    # A moving ref must not relabel newer contents as the already-resolved commit.
    from connectonion.rem import investigate
    git = investigate._git
    original = git(str(repo), "rev-parse", "HEAD")
    (repo / "README.md").write_text("# Tide\nA later unrelated direction.\n")
    subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.org",
                    "commit", "-qm", "Change direction later"], check=True)
    later = git(str(repo), "rev-parse", "HEAD")
    subprocess.run(["git", "-C", str(repo), "reset", "--hard", original], check=True, capture_output=True)

    def moving_ref(folder, *args):
        result = git(folder, *args)
        if args == ("rev-parse", "HEAD^{commit}"):
            subprocess.run(["git", "-C", folder, "reset", "--hard", later], check=True, capture_output=True)
        return result

    monkeypatch.setattr(investigate, "_git", moving_ref)
    packet = project_pages._repository_evidence(Notebook(root).read("projects/tide.md"), NOW.isoformat(), NOW.isoformat())
    assert next(item for item in packet if item["role"] == "readme")["source"].endswith(f":{original}:README.md")
    assert "Warn surfers" in next(item for item in packet if item["role"] == "readme")["text"]
    assert "Change direction later" not in next(item for item in packet if item["role"] == "recent-commits")["text"]


def _fake_runner(page_from):
    """A runner that writes the candidate the prompt names, as co ai would."""
    calls = []

    def run(workdir, prompt, config, stage):
        calls.append(prompt)
        candidate = Path(re.search(r"(?:NEW file|existing page at) (\S+candidate\.md)", prompt)[1])
        candidate.write_text(page_from(prompt))
        return {"outcome": "natural", "result": "read 1 message", "usage": {"input_tokens": 100}}
    run.calls = calls
    return run


def test_repository_context_survives_mutable_file_changes_and_rejects_tampering(tmp_path):
    from connectonion.rem.reader_model import cited_context
    from connectonion.rem.files import maintenance_lock
    item = project_pages.repository_snapshots([{"role": "readme", "source": "file:/repo/README.md",
        "text": "# Tide\nWarn surfers.", "timestamp": "2026-10-02T01:00:00Z"}])[0]
    with maintenance_lock(tmp_path):
        assert project_pages.retain_repository_context(tmp_path, [item], set()) == 0
        assert project_pages.retain_repository_context(tmp_path, [item], {item["source"]}) == 1
    later = project_pages.repository_snapshots([{**item, "source": item["origin"], "text": "# Tide\nNew direction."}])[0]
    assert later["source"] != item["source"]
    context = cited_context(tmp_path, [{"text": "- [1] " + item["source"]}])[item["source"]]
    assert context["excerpt"] == "# Tide\nWarn surfers."
    assert context["time"] == "" and context["captured_at"] == item["timestamp"]
    assert context["origin"] == item["origin"]
    path = tmp_path / ".state/project-sources" / (item["source"].split(":")[1] + ".json")
    assert path.stat().st_mode & 0o777 == 0o600
    saved = json.loads(path.read_text())
    path.write_text(json.dumps({**saved, "text": "Wrong body."}))
    assert cited_context(tmp_path, [{"text": "- [1] " + item["source"]}]) == {}


def test_repository_context_shows_a_cited_note_deep_in_a_large_file(tmp_path):
    from connectonion.rem.files import maintenance_lock
    from connectonion.rem.reader_model import cited_context
    original = "Background.\n" * 4_500 + "This dated note records the pending branch.\n"
    item = project_pages.repository_snapshots([{
        "role": "project-file", "snapshot_kind": "git-file", "source": "git:/repo:" + "a" * 40 + ":NOW.md",
        "text": original, "timestamp": "2026-07-24T00:00:00Z"}])[0]
    with maintenance_lock(tmp_path):
        assert project_pages.retain_repository_context(tmp_path, [item], {item["source"]}) == 1
    context = cited_context(tmp_path, [{"text": "- [1] " + item["source"]}])[item["source"]]
    assert "pending branch" in context["excerpt"]
    assert not context["truncated"]


def _page_citing(source):
    page = Notebook.__new__(Notebook)  # only for PROJECT_SECTIONS
    lines = ["# tide"]
    for section in page.PROJECT_SECTIONS:
        lines += ["", f"## {section}"]
        if section == "What it is":
            lines.append("A swell warning tool for surfers. [1]")
        elif section == "Paths":
            lines += ["- /work/tide", "- Sessions: 2", "- First seen: 2026-09-01", "- Last seen: 2026-09-29"]
        else:
            lines.append("- Unknown")
    lines += ["", "## Sources", f"- [1] {source} — 2026-09-28", ""]
    return "\n".join(lines)


def test_a_page_is_written_once_from_the_material_and_the_status_line_says_so(world):
    codex(world.codex / "2026/09/20/rollout-a.jsonl", "/work/tide",
          [("user", "Tide should warn surfers. key sk-live-51Hq8ZzExampleSecretKey0042", 1)])
    extract(world.root, world.subs)
    source = stored(world.root, "projects/tide.md")[0]["source"]
    run = _fake_runner(lambda prompt: _page_citing(source))
    out = write_page(world.root, "projects/tide.md", config={**default_config(), "model": "default", "models": dict.fromkeys(LEVEL_MODELS, "default")}, run=run)
    page = world.notebook.read("projects/tide.md")
    assert "A swell warning tool for surfers. [1]" in page
    assert re.search(r"^Investigation: .*written \d{4}-\d\d-\d\d \(own messages: codex\)$", page, re.M)
    metrics = json.loads(next((world.root / ".state/tasks").glob("projects-*/result.json")).read_text())
    assert (metrics["harness"], metrics["model"], metrics["speed"]) == ("codex", "default", "standard")
    assert page_state(world.root, "projects/tide.md")["written_through"] == out["through"]
    assert page_state(world.root, "projects/tide.md")["last_page_coverage"] == {
        "inputs_read": 1, "inputs_available": 1, "scope": "queued"}
    from connectonion.rem import store
    indexed = store._rows(world.root, "select * from projects where record = ?", ("projects/tide.md",))
    assert indexed[0]["written"] is True
    assert indexed[0]["name"] == "tide"
    assert queue(world.root) == [] or "projects/tide.md" not in [r["record"] for r in queue(world.root)]
    prompt = run.calls[0]
    assert "# A project page from the user's own messages" in prompt and "# A project's page" in prompt
    assert "sk-live" not in prompt and "Tide should warn surfers" in prompt
    # The run's own prompt lands in a session file too; it must never be read
    # back as something the user typed.
    from connectonion.rem.source import INJECTED_BLOCK
    assert INJECTED_BLOCK.match(prompt) and not prompt.startswith("/")


@pytest.fixture
def atlas(tmp_path, monkeypatch):
    # One UTC date for every message; the tests below that cross midnight say so.
    return _atlas_world(tmp_path, monkeypatch, "UTC", NOW.replace(hour=12, minute=0, second=0, microsecond=0))


def _atlas_world(tmp_path, monkeypatch, zone, now):
    monkeypatch.setattr("connectonion.rem.config.local_timezone", lambda: zone)
    monkeypatch.setitem(globals(), "NOW", now)
    root, record = tmp_path / "rem", "projects/atlas.md"
    prepare(root)
    notebook = Notebook(root)
    notebook.stub_project(record, "Atlas", ["/work/atlas"])
    sentences = ["Atlas 让团队更快找到资料。", "Keep Atlas search local.", "Please add Atlas export.",
                 "Show the source beside each result.", "Use example.com for the demo.",
                 "Keep the first screen simple.", "Search titles before bodies.",
                 "Let readers open the original.", "Keep the original language.",
                 "Save the document date.", "Group results by project.", "Keep Atlas offline."]
    codex_root = tmp_path / "codex"
    codex(codex_root / "rollout-atlas.jsonl", "/work/atlas",
          [("user", text, 1 - n / 100) for n, text in enumerate(sentences)])
    extract(root, {"codex": {"kind": "codex", "root": str(codex_root), "enabled": True}})
    packet = project_pages.repository_snapshots([
        {"role": "readme", "source": "file:/work/atlas/README.md", "text": "# Atlas repository packet",
         "timestamp": NOW.isoformat()}])
    monkeypatch.setattr(project_pages, "_repository_evidence", lambda *a, **kw: packet)
    return types.SimpleNamespace(root=root, record=record, notebook=notebook,
                                 messages=stored(root, record), config={**default_config(), "model": "default"})


def _atlas_page(messages, count=3):
    lines = ["# Atlas", "", "## What it is", "A local document search tool. [1]"]
    for section in Notebook.PROJECT_SECTIONS:
        if section == "What it is":
            continue
        lines += ["", f"## {section}"]
        index = {"Why it exists": 0, "Key decisions": 1, "Open threads": 2}.get(section)
        if index is not None:
            prefix = "- 2026-10-19 — " if section == "Key decisions" else "- "
            lines.append(f'{prefix}“{messages[index]["text"]}” [{index + 1}]')
        elif section == "Where it stands":
            lines += [f'- Requested: “{messages[n]["text"]}” [{n + 1}]' for n in range(3, count)]
            if count == 3:
                lines.append("- Unknown")
        elif section == "Paths":
            lines.append("- /work/atlas")
        else:
            lines.append("- Unknown")
    lines += ["", "## Sources"]
    lines += [f'- [{n + 1}] {message["source"]} — {message["timestamp"][:10]}'
              for n, message in enumerate(messages[:count])]
    return "\n".join(lines) + "\n"


@pytest.mark.parametrize("messages,quotes,unquoted,expected", [
    (10, 3, False, None), (11, 3, False, (3, 0)), (12, 8, False, None),
    (12, 9, True, (8, 1)),
])
def test_project_quote_floor(atlas, messages, quotes, unquoted, expected):
    page = _atlas_page(atlas.messages, quotes)
    if unquoted:
        page = page.replace(f'“{atlas.messages[1]["text"]}”', atlas.messages[1]["text"])
    assert project_pages.project_falls_short(page, messages) == expected


def test_project_quote_floor_ignores_sources_and_fenced_examples(atlas):
    page = _atlas_page(atlas.messages)
    page = page.replace("## Where it stands\n", "## Where it stands\n```\n" + '“Example quote”\n' * 8 + "```\n")
    page += '- [12] codex:atlas:12 — 2026-10-19, “Quoted source title”\n'
    assert project_pages.project_falls_short(page, 12) == (3, 0)


def test_project_quote_round_carries_saved_page_note_and_whole_first_write_material(atlas):
    turns, directories, saved = [], [], []

    def page_from(prompt):
        candidate = Path(re.search(r"existing page at (\S+candidate\.md)", prompt)[1])
        directory = candidate.parent
        directories.append(directory)
        turns.append(json.loads((directory / "material.json").read_text()))
        if len(turns) == 2:
            saved.append(atlas.notebook.read(atlas.record))
            assert candidate.read_text() == saved[0]
        return _atlas_page(atlas.messages, 3 if len(turns) == 1 else 9)

    run = _fake_runner(page_from)
    out = write_page(atlas.root, atlas.record, config=atlas.config, run=run)

    assert len(run.calls) == 2 and directories[0] != directories[1]
    assert any(item["role"] == "readme" for item in turns[0])
    assert turns[1][0] == {**turns[0][0], "text": f"The page as it stands, at {atlas.record}:\n\n{saved[0]}"}
    assert turns[1][1]["role"] == "round"
    assert turns[1][1]["text"] == project_pages.PROJECT_QUOTE_NOTE.format(quotes=3, decisions=0)
    assert turns[1][2:] == turns[0][1:]
    assert turns[1][2]["role"] == "coverage"
    assert any(item["role"] == "readme" for item in turns[1][2:])
    assert len([item for item in turns[1] if item["role"] == "user"]) == 12
    assert "Atlas repository packet" in run.calls[1]
    assert "# A project's page" in run.calls[1]
    assert project_pages._project_quote_counts(atlas.notebook.read(atlas.record)) == (9, 0)
    assert out["quote_round"] == {"quotes": [3, 9], "unquoted_decisions": [0, 0]}
    assert out["usage"]["input_tokens"] == 200
    metrics = json.loads((directories[0] / "result.json").read_text())
    assert metrics["quote_round"] == out["quote_round"]
    assert page_state(atlas.root, atlas.record)["written_through"] == out["through"]
    assert not list((atlas.root / ".state/tasks").glob("projects-*/material.*"))


def test_project_page_with_enough_quotes_needs_no_quote_round(atlas):
    run = _fake_runner(lambda prompt: _atlas_page(atlas.messages, 9))
    out = write_page(atlas.root, atlas.record, config=atlas.config, run=run)
    assert len(run.calls) == 1
    assert out["quote_round"] is None
    metrics = json.loads(next((atlas.root / ".state/tasks").glob("projects-*/result.json")).read_text())
    assert metrics["quote_round"] is None


def test_project_quote_round_can_repair_a_rejected_edit_once(atlas):
    calls = []

    def run(workdir, prompt, config, stage):
        calls.append(prompt)
        candidate = Path(re.search(r"(?:NEW file|existing page at) (\S+candidate\.md)", prompt)[1])
        page = _atlas_page(atlas.messages, 3 if len(calls) == 1 else 9)
        if len(calls) == 2:
            page = page.replace(atlas.messages[0]["text"], "Invented Atlas purpose.")
        candidate.write_text(page)
        return {"usage": {"input_tokens": 7}}

    out = write_page(atlas.root, atlas.record, config=atlas.config, run=run)

    assert len(calls) == 3
    assert "Review refused the page" in calls[2]
    assert project_pages._project_quote_counts(atlas.notebook.read(atlas.record)) == (9, 0)
    assert out["quote_round"] == {"quotes": [3, 9], "unquoted_decisions": [0, 0]}
    assert out["usage"]["input_tokens"] == 21


# Twelve messages from 24 hours to about 21 hours before "now", so each case crosses
# midnight in its own zone: UTC at 23:30Z, Sydney (UTC+11 in December) at 12:30Z (#3742).
ACROSS_MIDNIGHT = [("UTC", datetime(2026, 12, 13, 23, 30, tzinfo=timezone.utc)),
                   ("Australia/Sydney", datetime(2026, 12, 13, 12, 30, tzinfo=timezone.utc))]


@pytest.mark.parametrize("zone,now", ACROSS_MIDNIGHT)
def test_project_quote_round_may_move_last_activity_to_a_newer_day(tmp_path, monkeypatch, zone, now):
    atlas = _atlas_world(tmp_path, monkeypatch, zone, now)
    calls, first = [], []

    def page_from(prompt):
        calls.append(prompt)
        if len(calls) == 2:
            first.append(project_pages.last_activity(atlas.notebook.read(atlas.record)))
        return _atlas_page(atlas.messages, 3 if len(calls) == 1 else 9)

    out = write_page(atlas.root, atlas.record, config=atlas.config, run=_fake_runner(page_from))

    assert len(calls) == 2  # no repair over the moved date
    assert out["quote_round"] == {"quotes": [3, 9], "unquoted_decisions": [0, 0]}
    after = project_pages.last_activity(atlas.notebook.read(atlas.record))
    assert first[0].endswith("[3]") and after.endswith("[9]")
    assert first[0].split()[0] < after.split()[0]  # the round cited a message from the next local day


@pytest.mark.parametrize("zone,now", ACROSS_MIDNIGHT)
def test_project_quote_round_across_midnight_still_refuses_a_dropped_quote(tmp_path, monkeypatch, zone, now):
    atlas = _atlas_world(tmp_path, monkeypatch, zone, now)
    first = []

    def page_from(prompt):
        if not first:
            first.append(_atlas_page(atlas.messages))
            return first[0]
        return _atlas_page(atlas.messages, 9).replace(f'“{atlas.messages[2]["text"]}”', atlas.messages[2]["text"])

    out = write_page(atlas.root, atlas.record, config=atlas.config, run=_fake_runner(page_from))

    edited = atlas.notebook.read(atlas.record)
    assert all(f'“{message["text"]}”' in edited for message in atlas.messages[:3])
    assert out["quote_round"] == {"quotes": [3, 3], "unquoted_decisions": [0, 0]}


def test_project_quote_round_refuses_an_edit_that_drops_a_quote(atlas):
    saved = []

    def page_from(prompt):
        if not saved:
            saved.append(_atlas_page(atlas.messages))
            return saved[0]
        saved.append(atlas.notebook.read(atlas.record))
        return _atlas_page(atlas.messages, 9).replace(f'“{atlas.messages[2]["text"]}”', atlas.messages[2]["text"])

    run = _fake_runner(page_from)
    out = write_page(atlas.root, atlas.record, config=atlas.config, run=run)
    assert len(run.calls) == 3  # one repair was offered
    edited = atlas.notebook.read(atlas.record)
    assert all(f'“{message["text"]}”' in edited for message in atlas.messages[:3])
    assert out["quote_round"] == {"quotes": [3, 3], "unquoted_decisions": [0, 0]}
    assert page_state(atlas.root, atlas.record)["written_through"] == out["through"]


@pytest.mark.parametrize("failure,expected_calls,expected_tokens", [
    ("run", 2, 107), ("run_without_usage", 2, 100), ("os", 2, 100),
    ("promotion", 3, 114), ("repair", 3, 114),
    ("cleanup", 2, 107), ("metrics", 2, 107),
])
def test_project_quote_round_failure_keeps_first_write_accepted(atlas, monkeypatch, failure,
                                                               expected_calls, expected_tokens):
    from connectonion.rem import runner
    from connectonion.rem.runner import RunFailed
    calls, saved = [], []
    first = _fake_runner(lambda prompt: _atlas_page(atlas.messages))
    if failure == "cleanup":
        scrub = runner.scrub_task

        def failing_scrub(directory):
            scrub(directory)
            if directory.name.startswith("projects-quotes-"):
                raise OSError("Atlas cleanup failed")

        monkeypatch.setattr(runner, "scrub_task", failing_scrub)
    if failure == "metrics":
        write_json = project_pages.write_json

        def failing_metrics(path, value):
            if path.parent.name.startswith("projects-quotes-"):
                raise OSError("Atlas metrics failed")
            write_json(path, value)

        monkeypatch.setattr(project_pages, "write_json", failing_metrics)

    def run(workdir, prompt, config, stage):
        calls.append(prompt)
        if len(calls) == 1:
            return first(workdir, prompt, config, stage)
        if len(calls) == 2:
            saved.append(atlas.notebook.read(atlas.record))
        if failure == "os":
            raise OSError("Atlas runner unavailable")
        if failure == "run":
            raise RunFailed("Atlas quote edit failed", {"input_tokens": 7})
        if failure == "run_without_usage":
            raise RunFailed("Atlas quote edit failed")
        if failure == "none" or (failure == "repair_none" and len(calls) == 3):
            return None
        if failure == "repair" and len(calls) == 3:
            raise RunFailed("Atlas quote repair failed", {"input_tokens": 7})
        candidate = Path(re.search(r"(?:NEW file|existing page at) (\S+candidate\.md)", prompt)[1])
        page = _atlas_page(atlas.messages, 9)
        if failure == "promotion":
            # A misquote is salvageable; a missing title actually refuses promotion.
            page = page.removeprefix("# Atlas\n")
        if failure in ("repair", "repair_none"):
            page = page.replace(atlas.messages[0]["text"], "Invented Atlas purpose.")
        candidate.write_text(page)
        return {"usage": {"input_tokens": 7}}

    out = write_page(atlas.root, atlas.record, config=atlas.config, run=run)
    assert len(calls) == expected_calls
    if failure == "promotion":
        review = json.loads(next((atlas.root / ".state/tasks").glob("projects-quotes-*/review.json")).read_text())
        assert not review["accepted"]
        assert "Expected exactly one page title" in review["errors"]
    assert atlas.notebook.read(atlas.record).split("\nInvestigation:")[0].rstrip() == saved[0].split("\nInvestigation:")[0].rstrip()
    assert out["changed"] == [atlas.record]
    assert out["quote_round"] == {"quotes": [3, 3], "unquoted_decisions": [0, 0]}
    assert out["usage"]["input_tokens"] == expected_tokens
    assert page_state(atlas.root, atlas.record)["written_through"] == out["through"]


def test_project_quote_round_that_shrinks_the_page_restores_the_first_page(atlas):
    saved = []
    detail = (atlas.messages[0]["text"] + " ") * 120 + "[1]\n"

    def page_from(prompt):
        if not saved:
            saved.append(_atlas_page(atlas.messages).replace("## Why it exists\n", "## Why it exists\n" + detail))
            return saved[0]
        saved.append(atlas.notebook.read(atlas.record))
        return _atlas_page(atlas.messages, 9)

    run = _fake_runner(page_from)
    out = write_page(atlas.root, atlas.record, config=atlas.config, run=run)
    assert len(run.calls) == 3  # the repair also omitted the cited detail
    assert atlas.notebook.read(atlas.record).split("\nInvestigation:")[0].rstrip() == saved[1].split("\nInvestigation:")[0].rstrip()
    assert out["quote_round"] == {"quotes": [3, 3], "unquoted_decisions": [0, 0]}


def test_a_refused_page_leaves_its_messages_pending(world):
    codex(world.codex / "2026/09/20/rollout-a.jsonl", "/work/tide", [("user", "Tide warns surfers.", 1)])
    extract(world.root, world.subs)
    before = world.notebook.read("projects/tide.md")
    run = _fake_runner(lambda prompt: _page_citing("codex:made-up:1"))
    with pytest.raises(RemError, match="rejected"):
        write_page(world.root, "projects/tide.md", config={**default_config(), "model": "default"}, run=run)
    assert world.notebook.read("projects/tide.md") == before
    assert page_state(world.root, "projects/tide.md")["written_through"] == ""
    # In the one refusal ledger too, which nothing else wrote for the project writer (2026-10-15 audit).
    from connectonion.rem.refusals import refused_for
    assert refused_for(world.root, "projects/tide.md")["stage"] == "projects"
    # #2026: refused for this material, it waits for newer messages instead of
    # being retried with the same ones on every sync (~260k tokens, 0 changes).
    assert "projects/tide.md" not in [r["record"] for r in queue(world.root)]
    assert not list((world.root / ".state/tasks").glob("projects-*/material.*"))   # #2029
    codex(world.codex / "2026/09/21/rollout-b.jsonl", "/work/tide", [("user", "Tide now warns by SMS.", 0)])
    extract(world.root, world.subs)
    assert "projects/tide.md" in [r["record"] for r in queue(world.root)]


def test_the_page_s_size_and_the_limit_are_said_before_the_turn(tmp_path):
    """#2026: the 20k limit lived only in the review, so a 24.6k page was written
    at full length and refused."""
    from connectonion.rem.project_pages import prompt

    small = prompt(tmp_path, [{"role": "page", "text": "# t"}], tmp_path / "candidate.md", 4_000)
    large = prompt(tmp_path, [{"role": "page", "text": "# t"}], tmp_path / "candidate.md", 24_586)
    assert "must stay under 20,000 characters" in small
    assert "The page is 24,586 characters" in large and "the program moves it to the page's archive" in large


def test_write_pages_takes_a_portion_in_order_and_one_failure_does_not_stop_the_rest(world):
    codex(world.codex / "2026/09/20/rollout-a.jsonl", "/work/tide", [("user", "tide", 5)])
    codex(world.codex / "2026/09/20/rollout-b.jsonl", "/work/tide/docs", [("user", "docs", 1)])
    codex(world.codex / "2026/08/01/rollout-c.jsonl", "/work/old-bot", [("user", "bot", 40)])
    extract(world.root, world.subs)
    seen = []

    def write(record):
        seen.append(record)
        if record == "projects/tide-docs.md":
            raise RemError("Candidate rejected, kept at x: Missing citation")
    result = write_pages(world.root, limit=2, write=write)
    assert seen == ["projects/tide-docs.md", "projects/tide.md"]
    assert [row["outcome"] for row in result["pages"]] == ["refused", "accepted"]
    assert write_pages(world.root, limit=1, write=seen.append, gate=lambda: "budget spent") == \
        {"pages": [], "left": 3, "stopped": "budget spent"}


def test_the_skill_has_valid_frontmatter_and_is_not_composed_into_other_stages():
    from connectonion.skills_catalog import useful_skills_dir
    from connectonion.rem.runner import instructions
    text = (useful_skills_dir() / "rem-project-sessions/SKILL.md").read_text()
    front = yaml.safe_load(text.split("---\n")[1])
    assert front["name"] == "rem-project-sessions" and front["description"].strip()
    # Named outside rem-page-*: those are composed into every page-writing stage.
    for stage in ("init", "maintain", "investigate"):
        assert "# A project page from the user's own messages" not in instructions(stage)
    assert project_pages.instructions().startswith(text)


def test_projects_shows_the_order_and_the_cost_and_spends_nothing(world, monkeypatch):
    from typer.testing import CliRunner

    from connectonion.cli.main import app
    home = Path(os.environ["HOME"])
    codex(home / ".codex/sessions/2026/09/20/rollout-a.jsonl", "/work/tide", [("user", "tide", 1)])
    monkeypatch.setattr("connectonion.rem.runner.run_task", lambda *a, **k: pytest.fail("model called"))
    result = CliRunner().invoke(app, ["rem", "--root", str(world.root), "projects"])
    assert result.exit_code == 0, result.output
    assert "projects/tide.md  (last active" in result.stdout and "first write" in result.stdout
    assert "Cost: 1 model call(s)" in result.stdout and "Nothing was spent." in result.stdout
    assert "Work queued for the next scheduled run." not in result.stdout
    assert result.stdout.rstrip().endswith(f"Next: co rem --root {world.root} projects write")


def _two_active_projects(world):
    home = Path(os.environ["HOME"])
    codex(home / ".codex/sessions/2026/09/20/rollout-a.jsonl", "/work/tide", [("user", "tide", 1)])
    codex(home / ".codex/sessions/2026/09/20/rollout-b.jsonl", "/work/old-bot", [("user", "bot", 2)])


def test_projects_write_ends_with_a_readable_summary_not_a_yaml_dump(world, monkeypatch):
    """#2008: 1.9.0a5 ended `projects write` with `pages:` / `outcome: accepted` YAML."""
    from typer.testing import CliRunner

    from connectonion.cli.main import app
    _two_active_projects(world)
    monkeypatch.setattr("connectonion.rem.project_pages.write_page",
                        lambda root, record, **kw: {"record": record, "changed": [record]})
    monkeypatch.setattr("connectonion.rem.quota.read", lambda config: {"unknown": "no meter in tests"})
    result = CliRunner().invoke(app, ["rem", "--root", str(world.root), "projects", "write"])
    assert result.exit_code == 0, result.output
    assert "Wrote 2 project pages of 2." in result.stdout
    assert "  projects/tide.md: written" in result.stdout
    assert "outcome:" not in result.stdout and "pages:" not in result.stdout
    assert "billed input tokens" in result.output and "(1 new message, first write)" not in result.output


def test_ctrl_c_in_projects_write_names_what_was_written_and_the_next_command(world, monkeypatch):
    from typer.testing import CliRunner

    from connectonion.cli.main import app
    _two_active_projects(world)
    done = []

    def write(root, record, **kw):
        if done:
            raise KeyboardInterrupt
        done.append(record)
        return {"record": record, "changed": [record]}

    monkeypatch.setattr("connectonion.rem.project_pages.write_page", write)
    monkeypatch.setattr("connectonion.rem.quota.read", lambda config: {"unknown": "no meter in tests"})
    result = CliRunner().invoke(app, ["rem", "--root", str(world.root), "projects", "write"])
    assert result.exit_code == 130
    assert f"Stopped: 1 page written before the stop ({done[0]}), and kept." in result.stdout
    assert "Work queued for the next scheduled run." not in result.stdout
    assert result.stdout.rstrip().endswith(f"Next: co rem --root {world.root} projects write")


def test_one_new_message_is_singular(world):
    from connectonion.cli.commands.rem_projects import _order_lines
    row = {"record": "projects/tide.md", "last_activity": "2026-09-29T00:00:00Z", "new_messages": 1,
           "mode": "first", "left_out": 0}
    assert _order_lines([row]) == ["  projects/tide.md  (last active 2026-09-29, 1 message, first write)"]


def test_a_project_page_is_also_given_the_start_of_its_readme(tmp_path):
    """#2060: written from the user's typed requests alone, connectonion's page
    described only REM and said "Owner: Unknown" for the owner's own repository."""
    root = tmp_path / "rem"
    prepare(root)
    folder = tmp_path / "work" / "tide"
    folder.mkdir(parents=True)
    (folder / "README.md").write_text("# Tide\n\nA swell warning tool for surfers.\n" + "x" * 5000)
    Notebook(root).stub_project("projects/tide.md", "tide", [str(folder)])
    [readme] = project_pages._readme(Notebook(root).read("projects/tide.md"), NOW.isoformat())
    assert readme["source"] == f"file:{folder / 'README.md'}"                # citable by its path
    assert "README.md" in readme["text"] and str(folder) not in readme["text"]
    assert "A swell warning tool for surfers." in readme["text"]
    assert len(readme["text"]) < project_pages.README_CHARS + 200            # the start, not the file
    Notebook(root).stub_project("projects/bare.md", "bare", [str(tmp_path / "work" / "bare")])
    assert project_pages._readme(Notebook(root).read("projects/bare.md"), NOW.isoformat()) == []


def test_the_material_carries_the_readme_beside_the_messages(world, monkeypatch):
    codex(world.codex / "2026/09/20/rollout-a.jsonl", "/work/tide", [("user", "Add a tide chart.", 1)])
    extract(world.root, world.subs)
    readme = {"role": "readme", "source": "file:/work/tide/README.md", "timestamp": "t", "text": "Tide."}
    monkeypatch.setattr(project_pages, "_readme", lambda page, stamp: [readme])
    items, _ = project_pages.material(world.root, "projects/tide.md")
    packet = next(item for item in items if item["role"] == "readme")
    assert packet["origin"] == readme["source"] and packet["text"] == readme["text"]
    assert sum(1 for item in items if item["role"] == "user") == 1


@pytest.mark.parametrize("accepted", [False, True])
def test_only_an_accepted_project_keeps_its_cited_repository_packet(world, monkeypatch, accepted):
    codex(world.codex / "rollout-packet.jsonl", "/work/tide", [("user", "What does Tide do?", 1)])
    extract(world.root, world.subs)
    item = {"role": "readme", "source": "file:/work/tide/README.md", "timestamp": "2026-10-02T01:00:00Z",
            "text": "A swell warning tool for surfers."}
    monkeypatch.setattr(project_pages, "_repository_evidence", lambda *args, **kwargs: [item])
    source = project_pages.repository_snapshots([item])[0]["source"]
    run = _fake_runner(lambda prompt: _page_citing(source if accepted else "codex:made-up:1"))
    if accepted:
        write_page(world.root, "projects/tide.md", config={**default_config(), "model": "default"}, run=run)
        assert project_pages.repository_context(world.root, source)["excerpt"] == item["text"]
    else:
        with pytest.raises(RemError, match="rejected"):
            write_page(world.root, "projects/tide.md", config={**default_config(), "model": "default"}, run=run)
        assert not list((world.root / ".state/project-sources").glob("*.json"))


def test_project_items_keep_where_workspace_input_was_supplied():
    item = project_pages._message_items([{"source": "codex:test:1", "timestamp": "2026-10-02T01:00:00Z",
        "tool": "codex", "cwd": "/work/docs-site", "typed_in": "/work/platform", "text": "Add a backend API."}])[0]
    assert item["folder"] == "/work/docs-site" and item["typed_in"] == "/work/platform"


def test_initial_writer_can_search_fixed_implementation_and_declared_cli(tmp_path):
    repo = tmp_path / "invoice"
    (repo / "src/app").mkdir(parents=True)
    (repo / "README.md").write_text("Download PDF at /api/invoice.pdf")
    (repo / "package.json").write_text('{"bin":{"invoice-pdf":"invoice-pdf"}}')
    (repo / "invoice-pdf").write_text("#!/bin/sh\nexec node scripts/render.ts\n")
    (repo / "fixture.json").write_text('{"expected":"example"}')
    (repo / "verify.sh").write_text("#!/bin/sh\nnode scripts/check.ts")
    original = '\n  const href = "/api/invoice.pdf";\n' + "// padding\n" * 1200
    (repo / "src/app/page.tsx").write_text(original)
    (repo / "src/app/link.tsx").symlink_to("page.tsx")
    (repo / ".env").write_text("PASSWORD=must-not-read")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.org",
                    "commit", "-qm", "Add invoice"], check=True)
    revision = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    (repo / "src/app/page.tsx").write_text("uncommitted different implementation")
    packet = project_pages.repository_snapshots(project_pages._repository_evidence(
        "## Paths\n- " + str(repo) + "\n", NOW.isoformat(), NOW.isoformat()))
    code = [item for item in packet if item.get("snapshot_kind") == "git-file"]
    assert any(item["origin"].endswith(f":{revision}:invoice-pdf") for item in code)
    assert any(item["origin"].endswith(":fixture.json") for item in code)
    assert any(item["origin"].endswith(":verify.sh") for item in code)
    page = next(item for item in code if item["origin"].endswith(":src/app/page.tsx"))
    assert len(page["text"]) > 9000 and "/api/invoice.pdf" in page["text"]
    assert page["text"] == original
    assert "uncommitted" not in page["text"]
    assert not any(item["origin"].endswith(":src/app/link.tsx") for item in code)
    assert "must-not-read" not in json.dumps(packet)
    tree = next(item for item in code if item["origin"].endswith(":tracked-files"))
    assert "src/app/page.tsx" in tree["text"] and "src/app/api" not in tree["text"]
    task = tmp_path / "task"
    task.mkdir()
    prompt = project_pages.prompt(task, packet, task / "candidate.md")
    assert page["text"] not in prompt and "source index" in prompt.lower()
    index = task / "repository/index.md"
    assert index.exists() and "src/app/page.tsx" in index.read_text()
    assert "do not read any other file" not in prompt
    from connectonion.rem.files import maintenance_lock
    with maintenance_lock(tmp_path / "rem"):
        assert project_pages.retain_repository_context(tmp_path / "rem", code, {page["source"]}) == 1
    context = project_pages.repository_context(tmp_path / "rem", page["source"])
    assert context["excerpt"] == page["text"].strip()[:project_pages.REPOSITORY_EXCERPT_CHARS]
    assert context["time"] == "" and context["captured_at"] == NOW.isoformat()


def test_written_project_paths_still_resolve_after_markdown_formatting():
    from connectonion.rem.investigate import project_paths
    page = "## Paths\n- `/work/invoice project` — project repository. [1]\n- /work/other [2][3]\n"
    assert project_paths(page) == ["/work/invoice project", "/work/other"]


def test_large_project_selection_keeps_full_descriptions_entry_and_requested_feature(tmp_path, monkeypatch):
    repo = tmp_path / "large"
    (repo / "pkg/rem").mkdir(parents=True)
    for name in ("a.py", "b.py", "c.py"):
        (repo / name).write_text("print('unrelated')\n")
    (repo / "README.md").write_text("# Large\n" + "logo wall\n" * 400 + "Important product flow below the first prefix.\n")
    (repo / "pyproject.toml").write_text('[project]\nname="large"\n' + "# dependencies\n" * 140
        + '[project.scripts]\nco="pkg.main:cli"\n')
    (repo / "pkg/main.py").write_text("def cli():\n    return 'entry'\n")
    (repo / "pkg/rem/writer.py").write_text("def write():\n    return 'requested'\n")
    (repo / "docs").mkdir()
    (repo / "docs/lock.md").write_text("Later mention, supporting documentation.\n")
    (repo / "tests").mkdir()
    (repo / "tests/test_lock.py").write_text("def test_lock():\n    assert True\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.org",
                    "commit", "-qm", "Large source index"], check=True)
    monkeypatch.setattr(project_pages, "IMPLEMENTATION_FILES", 4)
    items = project_pages._repository_evidence("## Paths\n- " + str(repo) + "\n", NOW.isoformat(), NOW.isoformat(),
                                              requests="Check REM, then lock.")
    indexed = [item for item in items if item.get("snapshot_kind") == "git-file" and item["subject"] != "tracked-files"]
    assert {item["subject"] for item in indexed} == {"README.md", "pyproject.toml", "pkg/main.py", "pkg/rem/writer.py"}
    assert "Important product flow" in next(item["text"] for item in indexed if item["subject"] == "README.md")
    assert '[project.scripts]' in next(item["text"] for item in indexed if item["subject"] == "pyproject.toml")


def test_initial_source_index_states_omissions_and_preserves_complete_tree(tmp_path, monkeypatch):
    repo = tmp_path / "bounded"
    repo.mkdir()
    (repo / "a.py").write_text("# " + "x" * 300)
    (repo / "b.py").write_text("print('second')\n")
    (repo / "package-lock.json").write_text('{"ignored":"dependency metadata"}')
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.org",
                    "commit", "-qm", "Bounded sources"], check=True)
    revision = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    monkeypatch.setattr(project_pages, "IMPLEMENTATION_FILES", 1)
    # A deliberately small byte cap for the selected body; tree uses the real retention limit.
    monkeypatch.setattr(project_pages, "FILE_SNAPSHOT_CHARS", 256)
    items = project_pages._implementation_evidence(str(repo), revision, NOW.isoformat())
    assert len(items) == 1  # first selected file is too large, rather than supplied partially
    assert "0 of 2 eligible" in items[0]["text"]
    assert "[truncated]" in items[0]["text"]  # this deliberately tiny cap also bounds the tree
    monkeypatch.setattr(project_pages, "FILE_SNAPSHOT_CHARS", 1_000_000)
    items = project_pages._implementation_evidence(str(repo), revision, NOW.isoformat())
    assert len(items) == 2 and "a.py" in items[0]["text"] and "b.py" in items[0]["text"]
    assert "1 of 2 eligible" in items[0]["text"] and "omitted" in items[0]["text"]


def test_implementation_evidence_neither_reads_nor_lists_diary_files(tmp_path):
    repo = tmp_path / 'work'
    (repo / 'journal').mkdir(parents=True)
    (repo / 'journal/PEOPLE.md').write_text('Mia Chen [sensitive] diary entry.')
    (repo / 'PEOPLE.md').write_text('Avery Lin reviews the delivery.')
    subprocess.run(['git', 'init', '-q', str(repo)], check=True)
    subprocess.run(['git', '-C', str(repo), 'add', '.'], check=True)
    subprocess.run(['git', '-C', str(repo), '-c', 'user.name=Avery Lin', '-c',
                    'user.email=avery@example.org', 'commit', '-qm', 'Add invented notes'], check=True)
    revision = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip()

    items = project_pages._implementation_evidence(str(repo), revision, NOW.isoformat())
    assert {item['subject'] for item in items} == {'tracked-files', 'PEOPLE.md'}
    assert 'journal' not in items[0]['text'] and 'PEOPLE.md' in items[0]['text']
    assert any('Avery Lin reviews the delivery.' in item['text'] for item in items)
    assert all('[sensitive]' not in item['text'] for item in items)


def test_pending_excludes_messages_typed_in_diary_subfolders(world):
    record = 'projects/tide.md'
    codex(world.codex / 'rollout-j.jsonl', '/work/tide/journal',
          [('user', 'Mia Chen [sensitive] diary entry.', 1)])
    codex(world.codex / 'rollout-a.jsonl', '/work/tide',
          [('user', 'Avery Lin reviews the delivery.', 2)])
    extract(world.root, world.subs)
    messages = stored(world.root, record)
    assert {m['cwd'] for m in messages} == {'/work/tide', '/work/tide/journal'}

    messages, mode = project_pages.pending(world.root, record)
    assert mode == 'first'
    assert [m['text'] for m in messages] == ['Avery Lin reviews the delivery.']
    mark_written(world.root, record, ago(3))
    messages, mode = project_pages.pending(world.root, record)
    assert mode == 'update'
    assert [m['text'] for m in messages] == ['Avery Lin reviews the delivery.']


def test_the_busiest_project_comes_first_and_recency_only_breaks_ties(world):
    """#2079: by recency alone a fresh init wrote the owner's private journal
    before LayeredVisions (28 sessions) and browser (17)."""
    codex(world.codex / "2026/09/20/rollout-a.jsonl", "/work/tide/docs", [("user", "one docs note", 1)])
    codex(world.codex / "2026/08/01/rollout-c.jsonl", "/work/old-bot",
          [("user", f"bot work {n}", 30 + n) for n in range(6)])
    extract(world.root, world.subs)
    assert [r["record"] for r in queue(world.root, now=NOW)][:2] == ["projects/old-bot.md", "projects/tide-docs.md"]


def test_a_private_folder_is_mapped_but_never_queued(world):
    """#2079: the first run wrote up a diary repository's requests about family names."""
    world.notebook.stub_project("projects/journal.md", "journal", ["/Users/me/journal"])
    codex(world.codex / "2026/09/29/rollout-j.jsonl", "/Users/me/journal",
          [("user", f"diary entry {n}", 1) for n in range(9)])
    codex(world.codex / "2026/09/20/rollout-a.jsonl", "/work/tide", [("user", "tide work", 2)])
    extract(world.root, world.subs)
    assert "projects/journal.md" not in [r["record"] for r in queue(world.root, now=NOW)]
    assert project_pages.private("projects/journal.md", world.notebook.read("projects/journal.md"))
    assert not project_pages.private("projects/tide.md", world.notebook.read("projects/tide.md"))
    world.notebook.stub_project("projects/beta.md", "beta", ["/private/var/folders/x/beta"])
    assert not project_pages.private("projects/beta.md", world.notebook.read("projects/beta.md"))  # macOS temp
    from connectonion.rem.queue import order
    assert "projects/journal.md" not in [r["path"] for r in order(world.root, "projects")]

def test_a_project_turn_that_writes_no_candidate_gets_one_more_turn(world):
    """iter9 (2026-10-01): docs-site was lost to 'did not write candidate.md'
    after the investigation path had learned to ask again; project pages run
    their own turn and had not."""
    codex(world.codex / "2026/09/20/rollout-a.jsonl", "/work/tide", [("user", "Tide should warn surfers.", 1)])
    extract(world.root, world.subs)
    source = stored(world.root, "projects/tide.md")[0]["source"]
    writes = _fake_runner(lambda prompt: _page_citing(source))
    calls = []

    def run(workdir, prompt, config, stage):
        calls.append(prompt)
        if len(calls) == 1:
            return {"outcome": "natural", "result": "cannot write there", "usage": {"input_tokens": 100}}
        return writes(workdir, prompt, config, stage)

    write_page(world.root, "projects/tide.md", config={**default_config(), "model": "default"}, run=run)
    assert len(calls) == 2 and "writable" in calls[1]
    assert "A swell warning tool for surfers. [1]" in world.notebook.read("projects/tide.md")


def test_full_file_retention_does_not_expand_packet_bound_or_ignore_private_tail(tmp_path):
    from connectonion.rem.files import maintenance_lock
    items = project_pages.repository_snapshots([
        {'role': 'readme', 'source': 'file:/repo/README.md', 'text': 'a' * 9001},
        {'role': 'project-file', 'source': 'file:/repo/api.ts', 'snapshot_kind': 'local-file',
         'text': 'a' * 12000 + '\nA private plan [personal]'},
    ])
    with maintenance_lock(tmp_path):
        assert project_pages.retain_repository_context(tmp_path, items, {i['source'] for i in items}) == 1
    # The labelled file is kept locally, and shown only to the owner's own reader.
    private = items[1]['source']
    assert project_pages.repository_context(tmp_path, private) is None
    assert 'A private plan' in project_pages.repository_context(tmp_path, private, private=True)['excerpt']
    assert project_pages.repository_context(tmp_path, items[0]['source']) is None    # over the packet bound


def test_a_written_page_with_one_untraceable_citation_keeps_the_rest(world):
    """1.9.1b1's first real project page was refused for one untraceable
    citation; this writer had no repair, so the page was lost whole."""
    codex(world.codex / "2026/09/20/rollout-a.jsonl", "/work/tide", [("user", "Tide should warn surfers.", 1)])
    extract(world.root, world.subs)
    source = stored(world.root, "projects/tide.md")[0]["source"]
    page = _page_citing(source).replace("A swell warning tool for surfers. [1]",
                                        "A swell warning tool for surfers. [1]\n\nIt pages the lifeguards. [2]")
    page = page.replace(f"- [1] {source} — 2026-09-28", f"- [1] {source} — 2026-09-28\n- [2] codex:made-up:9 — 2026-09-28")
    write_page(world.root, "projects/tide.md", config={**default_config(), "model": "default"},
               run=_fake_runner(lambda prompt: page))
    saved = world.notebook.read("projects/tide.md")
    assert "A swell warning tool for surfers. [1]" in saved
    assert "lifeguards" not in saved and "made-up" not in saved


def test_a_written_page_citing_a_number_it_never_listed_keeps_the_rest(world):
    """1.9.2b1 lost LayeredVisions (300 sessions, the busiest project) and
    1.9.2b3 lost browser to 'Missing or duplicate citation': a marker with no
    Sources line, beside a good one. The page stayed 'not investigated yet'."""
    codex(world.codex / "2026/09/20/rollout-a.jsonl", "/work/tide", [("user", "Tide should warn surfers.", 1)])
    extract(world.root, world.subs)
    source = stored(world.root, "projects/tide.md")[0]["source"]
    page = _page_citing(source).replace("A swell warning tool for surfers. [1]",
                                        "A swell warning tool for surfers. [1][2]")
    write_page(world.root, "projects/tide.md", config={**default_config(), "model": "default"},
               run=_fake_runner(lambda prompt: page))
    saved = world.notebook.read("projects/tide.md")
    assert "A swell warning tool for surfers. [1]" in saved and "[2]" not in saved


def test_a_written_finding_resting_on_one_untraceable_citation_does_not_cost_the_page(world):
    """1.9.2b3 refused linkedin-workshop for 'Finding has unresolved citations
    in Insight: [11]'. This writer has no repair turn, so refusing threw away
    every other cited section with it."""
    codex(world.codex / "2026/09/20/rollout-a.jsonl", "/work/tide", [("user", "Tide should warn surfers.", 1)])
    extract(world.root, world.subs)
    source = stored(world.root, "projects/tide.md")[0]["source"]
    page = _page_citing(source).replace("## Open threads\n- Unknown", "## Open threads\n- Lifeguards want an SMS alert. [2]")
    page = page.replace(f"- [1] {source} — 2026-09-28", f"- [1] {source} — 2026-09-28\n- [2] codex:made-up:9 — 2026-09-28")
    write_page(world.root, "projects/tide.md", config={**default_config(), "model": "default"},
               run=_fake_runner(lambda prompt: page))
    saved = world.notebook.read("projects/tide.md")
    assert "A swell warning tool for surfers. [1]" in saved
    assert "Lifeguards" not in saved and re.search(r"## Open threads\n+- Unknown", saved)


def test_a_page_written_today_waits_for_tomorrow_unless_much_is_new(world):
    """projects/connectonion was rewritten at 06:05, 07:10 and 08:05 on 2026-10-13,
    for 1-3 messages each time, a full turn each."""
    from connectonion.rem.project_pages import UPDATE_MESSAGES
    codex(world.codex / "2026/09/20/rollout-a.jsonl", "/work/tide", [("user", "first", 0.5)])
    extract(world.root, world.subs)
    mark_written(world.root, "projects/tide.md", ago(0.5), now=NOW - timedelta(hours=2))
    codex(world.codex / "2026/09/20/rollout-a.jsonl", "/work/tide", [("user", "one more", 0)])
    extract(world.root, world.subs)
    since = ago(1)
    assert "projects/tide.md" not in [r["record"] for r in queue(world.root, since=since, now=NOW)]
    assert "projects/tide.md" in [r["record"] for r in queue(world.root, since=since,
                                                             now=NOW + timedelta(hours=19))]
    codex(world.codex / "2026/09/20/rollout-a.jsonl", "/work/tide",
          [("user", f"more {n}", 0) for n in range(UPDATE_MESSAGES)])
    extract(world.root, world.subs)
    assert "projects/tide.md" in [r["record"] for r in queue(world.root, since=since, now=NOW)]


def test_a_cited_file_that_is_not_utf8_is_read_not_a_crash(tmp_path, monkeypatch):
    """short-term-rental-agent (2026-10-15): a Windows-1252 file in the repository
    ("\x93", a curly quote) raised UnicodeDecodeError and lost the page twice."""
    import hashlib
    from connectonion.rem.project_pages import live_file_snapshot
    repo = tmp_path / "repo"
    repo.mkdir()
    note = repo / "pitch.txt"
    note.write_bytes(b"Fee: \x938% of net\x94 revenue\n")
    monkeypatch.setattr("connectonion.rem.investigate.project_paths", lambda page: [str(repo)])
    snapshot = live_file_snapshot("", f"file:{note}@{hashlib.sha256(note.read_bytes()).hexdigest()}")
    assert "8% of net" in snapshot["text"]


@pytest.mark.skipif(os.name == "nt", reason="file citations use POSIX paths")
def test_a_hashed_file_in_a_windows_mapped_non_git_project_is_accepted(monkeypatch, tmp_path):
    import hashlib

    from connectonion.rem import investigate
    from connectonion.rem.project_pages import live_file_snapshot

    project = tmp_path / "Projects" / "PROJECT_NAME"
    project.mkdir(parents=True)
    readme = project / "README.md"
    readme.write_text("A local project without Git metadata.\n")
    monkeypatch.setattr(investigate, "local_path", lambda value: str(project))
    page = "# PROJECT_NAME\n\n## Paths\n- D:\\Projects\\PROJECT_NAME\n\n## Sources\n"
    citation = f"file:{readme}@{hashlib.sha256(readme.read_bytes()).hexdigest()}"

    snapshot = live_file_snapshot(page, citation)

    assert snapshot["id"] == citation
    assert snapshot["text"] == "A local project without Git metadata.\n"


def test_a_project_under_a_diary_named_parent_is_private_until_investigated_on_purpose(world):
    """Review of #2618: a whole-path rule dropped the sessions of ~/Personal/shop-app, but
    `private()` read only the folder's own name, so the page could never be opted in."""
    record = 'projects/shop-app.md'
    world.notebook.stub_project(record, 'shop-app', ['/Users/a/Personal/shop-app'])
    codex(world.codex / 'rollout-s.jsonl', '/Users/a/Personal/shop-app',
          [('user', 'Ship the checkout page.', 1)])
    extract(world.root, world.subs)
    assert project_pages.private(record, world.notebook.read(record))
    assert project_pages.pending(world.root, record)[0] == []

    page = re.sub(r'^Investigation: .*$', 'Investigation: investigated 2026-10-20', world.notebook.read(record), flags=re.M)
    world.notebook.write(record, page)
    messages, mode = project_pages.pending(world.root, record)
    assert [m['text'] for m in messages] == ['Ship the checkout page.']

    world.notebook.stub_project('projects/atlas.md', 'atlas', ['/private/tmp/work/atlas'])
    assert not project_pages.private('projects/atlas.md', world.notebook.read('projects/atlas.md'))


def _harbour_page(tmp_path):
    """A fictional project page whose model-written Last activity cites the commit history
    of 1 October while a coding session of 20 October is listed (#2952)."""
    from connectonion.rem.files import state_path, write_json
    prepare(tmp_path)
    book = Notebook(tmp_path)
    book.stub_project("projects/harbour.md", "Harbour", ["/work/harbour"])
    commits, snapshot = "project-source:" + "a" * 64, "project-source:" + "b" * 64
    write_json(state_path(tmp_path, "project-sources/" + "a" * 64 + ".json"),
               {"id": commits, "origin": "git:/work/harbour:ef56ab78:recent-commits", "text": "ef56ab78 2026-10-01 notes"})
    write_json(state_path(tmp_path, "project-sources/" + "b" * 64 + ".json"),
               {"id": snapshot, "origin": "git:/work/harbour:checkout-state", "text": "clean"})
    page = book.read("projects/harbour.md")
    page = page.replace("- Last activity: Unknown", "- Last activity: 2026-10-01 — deployment notes (commit ef56ab78) [4]")
    page = page.replace("- Status: Unknown", "- Status: quiet since 2026-10-01 [4]")
    page = page.replace("- (none yet)", f"- [3] codex:session:harbour-plan — 2026-10-20\n- [4] {commits} — 2026-10-01\n"
                                        f"- [5] {snapshot} — 2026-11-02\n- [6] web:https://example.test/harbour — 2026-11-03")
    book.write("projects/harbour.md", page)
    return book


def test_last_activity_is_the_newest_dated_activity_on_the_page(tmp_path, monkeypatch):
    """Every dated source participates; the night round and promotion agree."""
    from connectonion.rem import facts, native_round, service
    from connectonion.rem.config import read_config
    book = _harbour_page(tmp_path)
    service.approve_sources(tmp_path)
    monkeypatch.setattr(service, "_selected_sources", lambda *args: {})
    monkeypatch.setattr("connectonion.rem.sessions.import_sessions", lambda *args, **kwargs: {})
    monkeypatch.setattr("connectonion.rem.project_material.extract", lambda *args, **kwargs: {})
    monkeypatch.setattr(native_round, "_jobs", lambda *args: [])
    native_round.prepare(tmp_path, read_config(tmp_path), scheduled=False)
    fact = facts.parse(book.read("projects/harbour.md"), "projects/harbour.md")["Last activity"][0]
    assert fact["value"] == "2026-11-03" and fact["citations"] == ["6"]


def test_a_promoted_project_page_cannot_date_its_activity_before_its_own_sources(tmp_path):
    from connectonion.rem import facts, runner
    book = _harbour_page(tmp_path)
    runner._write_page(book, "projects/harbour.md", book.read("projects/harbour.md"), [])
    page = book.read("projects/harbour.md")
    assert facts.parse(page, "projects/harbour.md")["Last activity"][0]["value"] == "2026-11-03"
    later = page.replace(re.search(r"(?m)^- Last activity:.*$", page)[0],
                         "- Last activity: 2026-10-25 — release planned in a session [3]")
    runner._write_page(book, "projects/harbour.md", later, [])
    saved = book.read("projects/harbour.md")
    fact = facts.parse(saved, "projects/harbour.md")["Last activity"][0]
    assert fact["value"] == "2026-11-03"
    assert re.search(rf"^- \[{fact['citations'][0]}\] web:https://example.test/harbour — 2026-11-03$", saved, re.M)


@pytest.mark.parametrize("value", ["Unknown", "2026-12-01 — planned release [3]"])
def test_project_activity_replaces_unknown_or_a_later_model_chosen_day(tmp_path, value):
    from connectonion.rem import facts
    book = _harbour_page(tmp_path)
    page = re.sub(r"(?m)^- Last activity:.*$", "- Last activity: " + value, book.read("projects/harbour.md"))
    after = project_pages.settle_last_activity(tmp_path, page)
    assert facts.parse(after, "projects/harbour.md")["Last activity"][0]["value"] == "2026-11-03"
    assert "quiet since 2026-10-01" not in after
    assert project_pages.settle_last_activity(tmp_path, after) == after
