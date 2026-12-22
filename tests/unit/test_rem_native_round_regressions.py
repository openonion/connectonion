"""Sprint 1: native investigation priority, final audits and bounded input coverage."""

import json
from pathlib import Path

import pytest

from connectonion.rem import daily, native, native_round, project_claim_review, project_pages, quota, runner, service
from connectonion.rem.config import default_config, prepare, read_config, set_config
from connectonion.rem.files import Notebook, RemError, read_json, state_path, write_json
from connectonion.rem.project_material import mark_written, page_state

pytestmark = pytest.mark.usefixtures("rem_clock")


@pytest.fixture
def notebook(tmp_path, monkeypatch):
    prepare(tmp_path)
    set_config(tmp_path, ["schedule.timezone", "UTC"])
    write_json(state_path(tmp_path, "subscriptions.json"), {})
    write_json(state_path(tmp_path, "consent.json"), {"authorized_at": service.now().isoformat()})
    monkeypatch.setattr(quota, "read", lambda config: {"unknown": "fixture"})
    monkeypatch.setattr(daily, "_clients", lambda sources: {})
    monkeypatch.setattr(runner, "run_task", lambda *a, **kw: pytest.fail("No child model"))
    monkeypatch.setattr(runner, "run_claim_task", lambda *a, **kw: pytest.fail("No child audit"))
    return tmp_path


def save_round(root, jobs, **extra):
    cursor = native_round.prepare(root, read_config(root), scheduled=False)
    cursor.update(batch={"done": True}, jobs=jobs, summaries=[], **extra)
    write_json(state_path(root, "round.json"), cursor)
    return cursor


@pytest.mark.parametrize("suffix,scheduled", [(".worktrees/probe", False), ("", True)])
def test_native_round_prepares_task_when_session_names_unreadable_folder(notebook, monkeypatch, suffix, scheduled):
    from datetime import timedelta
    from tests.unit.test_rem_sessions import codex, transcript
    directory = notebook / "transcripts"
    directory.mkdir()
    sources = {"codex": {"kind": "codex", "root": str(directory / "codex"),
                         "enabled": True, "consented": True,
                         "since": (service.now() - timedelta(days=1)).isoformat()}}
    write_json(state_path(notebook, "subscriptions.json"), sources)
    write_json(state_path(notebook, "worker.json"), {"enabled": True})
    protected = Path("/System/Volumes/Data/.fseventsd")
    rows = [codex("Inspect the unreadable folder", stamp=service.now().isoformat()),
            {"type": "response_item", "payload": {"type": "function_call", "name": "exec_command",
             "arguments": json.dumps({"cmd": "pwd", "workdir": str(protected / suffix)})}}]
    transcript((notebook, directory, sources), cwd="/work/fern", rows=rows)
    exists = Path.exists

    def denied(path):
        if path == protected / ".git":
            raise PermissionError(13, "Permission denied", str(path))
        return exists(path)

    monkeypatch.setattr(Path, "exists", denied)
    task = native.next_task(notebook, scheduled=scheduled)
    assert task["outcome"] == "task"
    assert read_json(state_path(notebook, "round.json"), {})["sessions"]["imported"] == 1


def audit_notes(task):
    directory = Path(task["material"])
    packet = read_json(directory / "audit-material.json", {})
    lines = []
    for row in packet["sources"]:
        parts = row["context"]["excerpt"].replace('"', '\n').splitlines()
        excerpt = max(parts, key=len)[:80]
        lines.append(f'[{row["citation"]}] PASS — excerpt: "{excerpt}"\n')
    (directory / "notes.md").write_text("".join(lines))


def accept(root, task):
    result = native.submit(root, task["id"])
    if result.get("stage") == "claim-audit":
        audit_notes(result)
        Path(result["candidate"]).write_text('{"verdict":"PASS","findings":[]}')
        result = native.submit(root, task["id"])
    return result


def test_native_limits_default_to_eight_pages_and_two_hundred_calls():
    limits = default_config()["limits"]
    assert limits["runner_calls_per_day"] == 200
    assert limits["quota_floor_percent"] == 90


def test_native_offers_jobs_before_summaries(notebook, monkeypatch):
    cursor = save_round(notebook, [{"record": "people/fern.md", "kind": "person"}])
    Notebook(notebook).stub_project("projects/session.md", "Session")
    cursor["summaries"] = [{"record": "projects/session.md", "key": "session"}]
    monkeypatch.setattr(native_round, "_prepare_job", lambda *a: {"stage": "investigate"})
    monkeypatch.setattr(native_round.sessions, "prepare", lambda *a, **kw: {})
    assert native_round.prepare_task(notebook, cursor, read_config(notebook), notebook)["stage"] == "investigate"


def test_native_queues_at_most_its_configured_summaries(notebook, monkeypatch):
    # Five until 2026-11-17: a summary is under a minute, so a round takes limits.summaries_per_round (40).
    monkeypatch.setattr(native_round.sessions, "_summary_candidates", lambda root, limit: list(range(limit)))
    cursor = native_round.prepare(notebook, read_config(notebook), scheduled=False)
    assert len(cursor["summaries"]) == 40


@pytest.mark.parametrize("own_page", [False, True])
def test_native_submit_hashes_only_its_own_pages(notebook, own_page):
    from connectonion.rem import reflections
    book, record, other = Notebook(notebook), "people/fern.md", "people/robin.md"
    book.stub_person(record, "Fern Vale", ["fern@example.test"], email="fern@example.test")
    book.stub_person(other, "Robin Lake", ["robin@example.test"], email="robin@example.test")
    row = reflections.add(notebook, record, "Fern requested a pilot review.", author="Casey Reed",
                          basis="Original request", kind="correction")
    task = native.next_task(notebook)
    text = book.read(record).replace("## Who they are\n- Unknown — not investigated yet",
                                    "## Who they are\n- Fern requested a pilot review. [1]")
    Path(task["candidate"]).write_text(text.replace("## Sources\n", f"## Sources\n- [1] reflection:{row['id']}\n"))
    book.path(record if own_page else other).write_text(book.read(record if own_page else other) + "\nExternal edit.\n")
    if own_page:
        with pytest.raises(RemError, match="Task input changed"):
            native.submit(notebook, task["id"])
    else:
        assert accept(notebook, task)["outcome"] == "accepted"


def test_native_audit_packet_excludes_carried_claims_before_model_call(notebook):
    before = "# Fern\n\n## Work\nFern requested a review. [1]\n\n## Sources\n- [1] codex:old\n"
    after = before.replace("## Sources", "Fern requested a demo. [2]\n\n## Sources") + "- [2] codex:new\n"
    items = [{"source": "codex:old", "text": "Please review."}, {"source": "codex:new", "text": "Please demo."}]
    task = project_claim_review.prepare(Notebook(notebook), after, items=items, carried=before,
                                        native=True, directory=notebook)
    packet = read_json(notebook / "audit-material.json", {})
    assert "Fern requested a review." not in packet["candidate"]
    assert "Fern requested a demo." in packet["candidate"]
    assert [row["source_id"] for row in packet["sources"]] == ["codex:new"]
    assert "Fern requested a review." not in (notebook / "audit-material.md").read_text()


@pytest.mark.parametrize("verdict", ["PASS", "FAIL"])
def test_native_multi_round_page_has_one_final_audit_and_no_early_promotion(notebook, monkeypatch, verdict):
    book, record = Notebook(notebook), "orgs/fern-lab.md"
    book.stub_org(record, "Fern Lab", ["fern.example.test"], [])
    original = book.read(record)
    items = [{"role": "user", "source": "codex:fern:1", "text": "Please review the Fern Lab pilot."}]
    state = {"record": record, "parts": [items, [{"role": "user", "source": "codex:fern:2", "text": "Please continue the review."}]], "context": [],
             "page": {"role": "page", "record": record, "source": "investigation:page", "text": original},
             "number": 1, "multi": True, "edited": False, "ledgers": [], "leads": [], "changed": [],
             "refused_sources": [], "refused_rounds": [], "searched": [], "repository_items": [], "session_items": []}
    monkeypatch.setattr(native_round, "_prepare_investigation", lambda *a: state)
    monkeypatch.setattr(native_round.investigate, "record_result", lambda *a, **kw: None)
    save_round(notebook, [{"record": record, "kind": "org"}])
    audits = 0
    for index in range(8):
        task = native.next_task(notebook)
        assert task["outcome"] == "task", task
        candidate = Path(task["candidate"])
        if index == 0:
            candidate.write_text(original.replace("## Sources\n", "## Sources\n- [1] codex:fern:1\n")
                                 .replace("## Who they are\n", "## Who they are\n- A pilot review was requested. [1]\n"))
        result = native.submit(notebook, task["id"])
        assert book.read(record) == original
        if result.get("stage") == "claim-audit":
            audits += 1
            assert index >= 2, "Investigation rounds must finish before the audit"
            decision = {"verdict": verdict, "findings": [] if verdict == "PASS" else [{
                "claim": "A pilot review was requested.", "issue": "Synthetic failure", "evidence": "Fixture",
                "required_correction": "Correct the claim"}]}
            audit_notes(result)
            Path(result["candidate"]).write_text(json.dumps(decision))
            result = native.submit(notebook, task["id"])
            assert result["outcome"] == ("accepted" if verdict == "PASS" else "refused")
            break
        assert result["outcome"] == "accepted", result.get("reason", result)
    assert audits == 1
    assert (book.read(record) != original) == (verdict == "PASS")
    if verdict == "PASS":
        cursor = read_json(state_path(notebook, "round.json"), {})
        cursor["investigation_left"] = 0
        write_json(state_path(notebook, "round.json"), cursor)
        assert native.next_task(notebook)["outcome"] == "done"


@pytest.mark.parametrize("changed,report", [(False, ""), (False, "NO CHANGE"), (False, "NO CHANGE:"),
                                            (True, "Read the supplied input."),
                                            (False, "NO CHANGE: this asks about a different project.")])
def test_native_project_coverage_moves_only_for_changed_accepted_candidate(notebook, monkeypatch, changed, report):
    book, record = Notebook(notebook), "projects/fern.md"
    book.stub_project(record, "Fern")
    original = book.read(record)
    seeded = notebook / "seed.md"
    seeded.write_text(original.replace("## What it is\n", "## What it is\n- The owner requested a prototype. [1]\n")
                      .replace("## Sources\n", "## Sources\n- [1] codex:fern:1\n"))
    runner._promote_candidate(book, record, seeded, original,
                              [{"role": "user", "source": "codex:fern:1", "text": "Please build a prototype."}],
                              notebook, None)
    before = book.read(record)
    old, new = "2026-10-01T00:00:00Z", "2026-10-02T00:00:00Z"
    mark_written(notebook, record, old, inputs_read=1, inputs_available=1)
    item = {"role": "user", "source": "codex:fern:2", "timestamp": new, "text": "Please review the pilot."}
    monkeypatch.setattr(project_pages, "material", lambda *a, **kw: ([
        {"role": "page", "record": record, "source": "investigation:page", "text": before}, item], new))
    monkeypatch.setattr(project_pages, "pending", lambda *a: ([item], "update"))
    save_round(notebook, [{"record": record, "kind": "project"}])
    # This is about the project's coverage: the round's tagging of the written page is not.
    monkeypatch.setattr("connectonion.rem.tag_stage.candidates", lambda root: [])
    task = native.next_task(notebook)
    if changed:
        Path(task["candidate"]).write_text(before.replace("## What it is\n", "## What it is\n- A pilot review was requested. [2]\n")
                                           .replace("## Sources\n", "## Sources\n- [2] codex:fern:2\n"))
    (Path(task["material"]) / "report.md").write_text(report)
    result = accept(notebook, task)
    if not changed and report in ("", "NO CHANGE", "NO CHANGE:"):
        assert result["outcome"] == "refused", result
        assert "inputs newer than the page's written_through" in result["reason"]
        assert "new inputs must be read" in result["reason"]
    else:
        assert result["outcome"] == "accepted", result
        for _ in range(3):
            following = native.next_task(notebook)
            if following["outcome"] == "done":
                break
            assert accept(notebook, following)["outcome"] == "accepted"
    assert page_state(notebook, record)["written_through"] == (new if changed else old)
    assert page_state(notebook, record)["last_page_coverage"]["inputs_read"] == 1


@pytest.mark.parametrize('before,after,expected', [
    ('## A\nUnknown.\n\n## B\nThe owner approved launch. [1]',
     '## A\nThe owner approved launch. [1]\n\n## B\nThe owner approved launch. [1]',
     '## A\nThe owner approved launch. [1]'),
    ('## Work\nAvery agreed. [1]\n\nAvery agreed. [1] Blake declined. [2]',
     '## Work\nAvery agreed. [1]\n\nAvery agreed. [1] Blake declined. [2] Casey approved launch. [3]',
     'Casey approved launch. [3]'),
])
def test_native_carried_filter_preserves_new_sections_and_overlapping_claims(before, after, expected):
    sources = '\n\n## Sources\n- [1] codex:first\n- [2] codex:second\n- [3] codex:third\n'
    filtered = project_claim_review._changed_candidate('# Fixture\n\n' + after + sources,
                                                       '# Fixture\n\n' + before + sources)
    assert expected in filtered
    assert filtered.count('The owner approved launch.') == (1 if '## A' in before else 0)


def test_project_draft_at_a_spent_portion_is_kept_while_translation_takes_its_turn(notebook, monkeypatch):
    # rc62 stopped the turn here ("investigation portion cap reached"); D-104 hands the turn to
    # translation and keeps the project draft for when investigation resumes.
    monkeypatch.setattr(native_round, 'prepare_translation', lambda *a: {'stage': 'translate'})
    monkeypatch.setattr(native_round, 'translation_share', lambda root: 4)
    cursor = save_round(notebook, [{'record': 'projects/fern.md', 'kind': 'project'}],
                        project_quote={'draft': 'Private draft'}, investigation_left=0)
    result = native_round.prepare_task(notebook, cursor, read_config(notebook), notebook)
    assert result == {'stage': 'translate'} and cursor['translation_left'] == 3
    assert cursor['job_index'] == 0 and not cursor.get('done')
    assert cursor['project_quote']['draft'] == 'Private draft'


def test_native_project_missing_candidate_is_a_repairable_refusal(notebook):
    book, record = Notebook(notebook), 'projects/fern.md'
    book.stub_project(record, 'Fern')
    candidate = notebook / 'missing.md'
    task = {'root': str(notebook), 'record': record, 'directory': str(notebook), 'candidate': str(candidate),
            'before': {record: book.read(record)}, 'items': [], 'config': read_config(notebook)}
    with pytest.raises(runner.RunFailed, match='Investigation did not write candidate.md'):
        project_pages.check(task, {}, native=True)


@pytest.mark.parametrize('included', [False, True])
def test_native_hashes_owner_page_only_when_material_includes_it(notebook, included):
    book, owner = Notebook(notebook), 'people/casey.md'
    book.stub_person(owner, 'Casey Reed', ['casey@example.test'])
    write_json(state_path(notebook, 'map.json'), {'owner': {'record': owner}})
    workspace = notebook / 'workspace'
    workspace.mkdir()
    items = [{'role': 'context', 'record': owner, 'text': book.read(owner)}] if included else []
    hashes = native._inputs(notebook, {'before': {}, 'items': items}, workspace, handler='runner')
    assert (str(book.path(owner)) in hashes) == included


def test_native_hashes_original_files_nested_in_evidence_material(notebook):
    source = notebook / 'attachment.txt'
    source.write_text('Original evidence.')
    originals = notebook / 'originals.json'
    write_json(originals, [{'role': 'attachment', 'source': 'file:attachment', 'file': str(source), 'text': 'Original evidence.'}])
    workspace = notebook / 'workspace'
    workspace.mkdir()
    task = {'before': {}, 'items': [{'role': 'original_evidence', 'file': str(originals)}]}
    hashes = native._inputs(notebook, task, workspace, handler='runner')
    assert str(source) in hashes
    source.write_text('Changed evidence.')
    assert not native._input_matches(notebook, {'task': task}, source, hashes[str(source)])


@pytest.mark.parametrize('changed', [False, True])
def test_legacy_project_completion_never_marks_unchanged_inputs_read(notebook, monkeypatch, changed):
    book, record = Notebook(notebook), 'projects/fern.md'
    book.stub_project(record, 'Fern')
    before = book.read(record)
    old, new = '2026-10-01T00:00:00Z', '2026-10-02T00:00:00Z'
    mark_written(notebook, record, old)
    if changed:
        book.path(record).write_text(before + '\nA previously audited update.\n')
    items = [{'role': 'user', 'timestamp': new, 'source': 'codex:fern:2', 'text': 'Please review.'}]
    monkeypatch.setattr(project_pages, 'pending', lambda *a: (items, 'update'))
    cursor = {'project_quote': {'before': {record: before}, 'items': items, 'through': new}, 'job_index': 0}
    assert native_round._project_task(notebook, cursor, read_config(notebook), notebook, record) is None
    assert page_state(notebook, record)['written_through'] == (new if changed else old)
    assert cursor['job_index'] == 1


def test_native_abstract_submit_promotes_a_batch_and_leaves_other_pages_alone(notebook, monkeypatch):
    from connectonion.rem import night, tag_stage, tasks
    monkeypatch.setattr(night, 'prepare', lambda *a, **kw: [])
    # The decisions written here are tag candidates since #3093; the round's tag turn is tested in test_rem_tag_stage.py.
    monkeypatch.setattr(tag_stage, 'candidates', lambda root, *a, **k: [])
    monkeypatch.setattr(tasks, 'auto_dispatch', lambda *a: None)
    save_round(notebook, [])
    book = Notebook(notebook)
    quote = 'Use Markdown for inspection instead of a database.'
    choice = (f'# Where to store pages\n\n“{quote}” [1]\n\n## Why\nInspection. [1]\n\n'
              '## Sources\n- [1] codex:fixture:7\n')
    book.write('sessions/fixture.md', f'# Fixture\n\n## Decisions\n- “{quote}” [1]\n\n## Sources\n- [1] codex:fixture:7\n')
    book.write('decisions/existing.md', choice)
    task = native.next_task(notebook)
    assert task['outcome'] == 'task' and task['stage'] == 'abstract'
    output = Notebook(Path(task['candidate']))
    output.write('decisions/existing.md', '## Why\n- The team can inspect the Markdown directly. [1]\n')
    output.write('decisions/new.md', choice)
    result = native.submit(notebook, task['id'])
    assert result['outcome'] == 'accepted', result
    assert result['changed'] == ['decisions/existing.md', 'decisions/new.md']
    assert native.next_task(notebook)['outcome'] == 'done'


def test_a_session_still_being_written_is_not_summarised_this_round(notebook, monkeypatch):
    """#3083 rc20 night: a live Claude Code session file changed under its summary task in 21 s
    and the task was parked "Task input changed". A file written since the round imported it waits."""
    from connectonion.rem import sessions
    live, still = notebook / "live.jsonl", notebook / "still.jsonl"
    live.write_text("{}\n")
    still.write_text("{}\n")
    imported = {path: {"size": path.stat().st_size, "mtime_ns": path.stat().st_mtime_ns} for path in (live, still)}
    write_json(state_path(notebook, "sessions.json"), {"files": {
        str(live): {**imported[live], "session": "claude:live", "record": "sessions/live.md"},
        str(still): {**imported[still], "session": "claude:still", "record": "sessions/still.md"}}, "sessions": {}})
    live.write_text("{}\n{\"more\": 1}\n")  # the session goes on after the import
    for name in ("live", "still"):
        page = Notebook(notebook).path(f"sessions/{name}.md")
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text(f"# {name}\n")
    monkeypatch.setattr(sessions, "prepare", lambda root, rows, config, **kw: {"rows": rows})
    cursor = {"phase": "daily-update", "summaries": [{"key": "claude:live", "record": "sessions/live.md"},
                                                     {"key": "claude:still", "record": "sessions/still.md"}]}
    task = native_round._summary_turn(notebook, cursor, read_config(notebook), notebook)
    assert task["record"] == "sessions/still.md" and task["task"]["input_paths"] == [str(still)]
    assert [row["key"] for row in cursor["summaries"]] == ["claude:still"]
    assert not sessions.being_written(notebook, "claude:still")


def test_a_stall_while_finishing_a_page_names_that_page_so_the_next_call_parks_it(tmp_path, monkeypatch):
    """#3128: the deadline fired while next finished the page it had investigated, and the stall said only
    "preparing the next task". With no page named, nothing was parked and the round stayed at that job: five
    calls a turn, eight turns, nothing done. The finish is now a named step, so the stall parks the page."""
    import pytest
    from connectonion.rem import native, native_round

    class Finished(Exception):
        pass

    def finish(root, cursor):
        raise Finished(dict(native._WATCH["skip"]))

    monkeypatch.setattr(native_round, "_reset_attempts", lambda root, cursor: None)
    monkeypatch.setattr(native_round, "prepare_batch", lambda *args: None)
    monkeypatch.setattr(native_round, "_finish_investigation", finish)
    cursor = {"phase": "daily-investigation", "started_at": "2026-11-18T14:08:41+00:00", "job_index": 200,
              "current": {"record": "skills/catalog/example.md", "finalized": True}, "jobs": []}
    with pytest.raises(Finished) as stopped:
        native_round.prepare_task(tmp_path, cursor, {}, tmp_path)
    assert stopped.value.args[0] == {"round": "2026-11-18T14:08:41+00:00", "job_index": 200, "record": "skills/catalog/example.md"}


def test_five_unnamed_stalls_in_a_row_hold_that_step_and_say_so_then_let_go(tmp_path, monkeypatch):
    """#3128: a deadline at a step that names no page parked nothing, so each turn spent five calls and fifty
    minutes on it. After five in a row the step is held, the reason says so, and six hours on it is tried again."""
    from datetime import timedelta
    from connectonion.rem import native, service
    from connectonion.rem.files import read_json, state_path, write_json
    clock = [service.now()]
    monkeypatch.setattr(service, "now", lambda: clock[0])
    write_json(state_path(tmp_path, "round.json"), {"started_at": "2026-11-18T14:08:41+00:00", "job_index": 200, "jobs": []})
    for _ in range(4):
        write_json(state_path(tmp_path, native.STALLED), {"label": "preparing the next task", "step": "preparing the next task"})
        native._skip_stalled(tmp_path)
        assert native._stall_hold(tmp_path) == ""
    write_json(state_path(tmp_path, native.STALLED), {"label": "preparing the next task", "step": "preparing the next task"})
    native._skip_stalled(tmp_path)
    held = native._stall_hold(tmp_path)
    assert "passed its deadline 5 times in a row while preparing the next task" in held and "co rem logs" in held
    clock[0] += timedelta(hours=6, minutes=1)
    assert native._stall_hold(tmp_path) == ""
    assert "unnamed_stalls" not in read_json(state_path(tmp_path, "round.json"), {})


def test_session_summary_skips_archived_head(tmp_path, monkeypatch):
    from connectonion.rem import native_round, sessions
    from connectonion.rem.files import Notebook, state_path, write_json

    stale = {"key": "archived", "record": "sessions/old.md"}
    valid = {"key": "valid", "record": "sessions/current.md"}
    book = Notebook(tmp_path)
    book.write(valid["record"], "# Current session\n")
    write_json(state_path(tmp_path, "sessions.json"), {"sessions": {"valid": valid["record"]}})
    cursor = {"phase": "daily-investigation", "summaries": [stale, valid]}
    monkeypatch.setattr(sessions, "prepare", lambda root, rows, config, **kw: {"rows": rows})

    prepared = native_round._summary_turn(tmp_path, cursor, {}, tmp_path)
    assert cursor["summaries"] == [valid]
    assert prepared["record"] == valid["record"]


@pytest.mark.parametrize("step", ["starting a new round: onboarding", "preparing the next task: onboarding"])
def test_an_onboarding_deadline_is_checkpointed_without_a_notebook_hold(tmp_path, step):
    now = service.now().isoformat()
    write_json(state_path(tmp_path, "round.json"), {"done": True, "batch": {"done": True}})
    write_json(state_path(tmp_path, native.STALLED), {
        "label": "starting a new round", "step": step, "at": now,
        "timings": {step: 582},
    })
    native._skip_stalled(tmp_path)

    def retried():
        pytest.fail("onboarding was retried in the same round")

    assert native_round._upkeep(tmp_path, "onboarding", retried) == []
    assert native._stall_hold(tmp_path) == ""
    assert state_path(tmp_path, "round.json").is_file()
    saved = read_json(state_path(tmp_path, native_round.UPKEEP), {})
    assert saved["onboarding"]["deferred"]["seconds"] == 582


def test_old_onboarding_hold_resumes_without_erasing_the_saved_round(tmp_path):
    from connectonion.rem import service

    original = {"done": True, "job_index": 28, "batch": {"done": True}}
    write_json(state_path(tmp_path, "round.json"), {
        **original, "unnamed_stalls": 5, "unnamed_stall_step": "starting a new round: onboarding",
        "unnamed_stall_at": service.now().isoformat(),
    })
    assert native._stall_hold(tmp_path) == ""
    assert read_json(state_path(tmp_path, "round.json"), {}) == original
    assert read_json(state_path(tmp_path, native_round.UPKEEP), {})["onboarding"]["value"] == []


def test_round_with_deferred_onboarding_finishes_as_partial(tmp_path, monkeypatch):
    from connectonion.rem import night_stats

    monkeypatch.setattr(night_stats, 'recent', lambda *a, **k: [{}])
    reason = "WeChat onboarding passed its deadline and will retry in the next round"
    cursor = {"slot": None, "changed": ["one.md"], "run": {"id": "fixture", "upkeep_deferred": reason}}
    native_round.finish(tmp_path, cursor)
    assert cursor["done"] is True
    assert cursor["run"]["outcome"] == "partial"
    assert cursor["run"]["reason"] == reason


def test_resuming_onboarding_stall_serves_later_work_and_preserves_collection(notebook, monkeypatch):
    from connectonion.rem import onboard

    step = native_round.ONBOARDING_STEP
    original_progress = {"gmail": {"cursor": "saved-mail-cursor"}}
    write_json(state_path(notebook, "progress.json"), original_progress)
    write_json(state_path(notebook, native.STALLED), {
        "label": native_round.ROUND_START, "step": step, "at": service.now().isoformat(),
        "timings": {step: 580},
    })
    record = "sessions/fixture.md"
    Notebook(notebook).write(record, "# Fixture\n")
    session = {"key": "fixture", "record": record, "turns": 1, "date": "2026-12-07", "time": "09:00",
               "project": "Fixture", "agent": "Codex", "messages": [], "reply": "", "artifacts": []}
    monkeypatch.setattr(native_round.sessions, "_summary_candidates", lambda root, limit: [session])
    monkeypatch.setattr(onboard, "run_due", lambda *a, **k: pytest.fail("onboarding was not deferred"))

    task = native.next_task(notebook)
    assert task["outcome"] == "task" and task["stage"] == "sessions-summary", task
    assert any("580 seconds" in notice and "next round" in notice for notice in task["notices"])
    cursor = read_json(state_path(notebook, "round.json"), {})
    assert cursor["batch"]["progress_before"]["gmail"] == original_progress["gmail"]
    assert cursor["run"]["upkeep_deferred"] in task["notices"]
    assert not state_path(notebook, native_round.UPKEEP).exists()
