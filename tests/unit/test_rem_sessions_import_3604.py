"""#3604 point 4: what a session page holds and which transcripts become one. Invented transcripts only.

Measured on the owner's machine (2026-12-01): 220 of 393 Codex pages were one program's job, 300 turns typed in the
desktop and phone apps were dropped as "automated", 8 compaction summaries were filed as his typing, and a page kept
his turns and the last reply only while the reader printed "not archived" under every turn.
"""

import json
from datetime import datetime, timezone

import pytest

from connectonion.rem import service
from connectonion.rem.config import prepare, set_config
from connectonion.rem.files import Notebook, read_json, state_path
from connectonion.rem.reader_model import session_detail
from connectonion.rem.sessions import import_sessions

NOW = datetime(2026, 10, 16, tzinfo=timezone.utc)


@pytest.fixture
def notebook(tmp_path, monkeypatch):
    root, transcripts = tmp_path / "notebook", tmp_path / "transcripts"
    prepare(root)
    set_config(root, ["schedule.timezone", "UTC"])
    transcripts.mkdir()
    subscriptions = {kind: {"kind": kind, "root": str(transcripts / kind), "enabled": True, "consented": True}
                     for kind in ("codex", "claude-code")}
    monkeypatch.setattr(service, "subscriptions", lambda root: subscriptions)
    monkeypatch.setattr(service, "mail_available", lambda kind: False)
    return root, transcripts


def codex(text, *, role="user", stamp="2026-10-15T09:12:00Z"):
    return {"type": "response_item", "timestamp": stamp,
            "payload": {"type": "message", "role": role,
                        "content": [{"type": "input_text" if role == "user" else "output_text", "text": text}]}}


def claude(text, *, role="user", stamp="2026-10-15T09:12:00Z", **fields):
    content = text if role == "user" else [{"type": "text", "text": text}]
    return {"type": role, "timestamp": stamp, "sessionId": fields.pop("session", "claude-session"), "cwd": "/work/demo",
            "entrypoint": "cli", "message": {"role": role, "content": content}, **fields}


def write(notebook, kind, session, rows, *, cwd="/work/demo", **meta):
    path = notebook[1] / kind / ("rollout-" + session + ".jsonl" if kind == "codex" else session + ".jsonl")
    path.parent.mkdir(exist_ok=True)
    if kind == "codex":
        rows = [{"type": "session_meta", "payload": {"id": session, "cwd": cwd, "source": "cli",
                                                     "originator": "codex_cli_rs", **meta}}, *rows]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    return path


def pages(root):
    book = Notebook(root)
    return {record: book.read(record) for record in book.list("sessions")}


# ---- the conversation ----

def test_a_page_carries_the_agents_reply_to_each_turn(notebook):
    write(notebook, "codex", "1111-aaaaaaaa", [
        codex("Draw the harbour map"), codex("Looking at the tiles.", role="assistant", stamp="2026-10-15T09:12:30Z"),
        codex("The map is drawn from the tide table.", role="assistant", stamp="2026-10-15T09:13:00Z"),
        codex("Now add the ferry line", stamp="2026-10-15T09:20:00Z"),
        codex("The ferry line is on the map.", role="assistant", stamp="2026-10-15T09:21:00Z")])
    import_sessions(notebook[0], now=NOW)
    page, = pages(notebook[0]).values()
    # What he typed is unchanged; the last thing the agent said before his next turn is that turn's reply.
    assert "## What you typed\n### 09:12\n> Draw the harbour map\n\n### 09:20\n> Now add the ferry line" in page
    assert "## Replies\n### Turn 1 · 09:13\n> The map is drawn from the tide table." in page
    assert "Looking at the tiles." not in page  # a step on the way, not the answer
    assert "## Final reply\n> The ferry line is on the map." in page
    assert page.index("## What you typed") < page.index("## Replies") < page.index("## Final reply") < page.index("## Sources")

    turns = session_detail(page, private=True)["session_messages"]
    assert [(turn["role"], turn["text"]) for turn in turns] == [
        ("user", "Draw the harbour map"), ("assistant", "The map is drawn from the tide table."),
        ("user", "Now add the ferry line"), ("assistant", "The ferry line is on the map.")]
    assert turns[1]["id"] == "session-reply-1" and turns[1]["time"] == "09:13"


def test_a_turn_the_agent_never_answered_has_no_reply_and_the_numbering_holds(notebook):
    write(notebook, "claude-code", "c1", [
        claude("First question"), claude("Second, before any answer", stamp="2026-10-15T09:13:00Z"),
        claude("Answer to the second.", role="assistant", stamp="2026-10-15T09:14:00Z"),
        claude("Third", stamp="2026-10-15T09:15:00Z")])
    import_sessions(notebook[0], now=NOW)
    page, = pages(notebook[0]).values()
    assert "### Turn 2 · 09:14\n> Answer to the second." in page and "### Turn 1" not in page
    roles = [(turn["role"], turn["text"]) for turn in session_detail(page, private=True)["session_messages"]]
    assert roles == [("user", "First question"), ("user", "Second, before any answer"),
                     ("assistant", "Answer to the second."), ("user", "Third")]


def test_a_long_reply_and_a_long_session_say_what_was_left_out(notebook):
    rows = []
    for index in range(60):
        rows += [codex(f"Question {index}", stamp=f"2026-10-15T09:{index:02}:00Z"),
                 codex("word " * 600, role="assistant", stamp=f"2026-10-15T09:{index:02}:30Z")]
    rows.append(codex("Last question", stamp="2026-10-15T10:30:00Z"))
    write(notebook, "codex", "2222-bbbbbbbb", rows)
    import_sessions(notebook[0], now=NOW)
    page, = pages(notebook[0]).values()
    replies = page.split("## Replies\n", 1)[1].split("\n## ", 1)[0]
    assert "[truncated by co rem: 1500 more characters in the source]" in replies  # each reply is cut at 1,500
    shown = replies.count("### Turn ")
    assert 0 < shown < 60 and len(replies) <= 62_000
    assert f"- Shown: {shown} of 60 replies (a page holds 60,000 characters of replies)" in replies


def test_a_reply_takes_the_privacy_level_of_the_turn_it_answers(notebook):
    write(notebook, "codex", "3333-cccccccc", [
        codex("[sensitive] The clinic letter says Tuesday"),
        codex("Noted: the clinic letter is for Tuesday.", role="assistant", stamp="2026-10-15T09:13:00Z"),
        codex("And the harbour map?", stamp="2026-10-15T09:20:00Z"),
        codex("The map is drawn.", role="assistant", stamp="2026-10-15T09:21:00Z"),
        codex("Thanks", stamp="2026-10-15T09:30:00Z")])
    import_sessions(notebook[0], now=NOW)
    page, = pages(notebook[0]).values()
    # A shared reader gets neither the labelled turn nor what the agent said back about it.
    shared = json.dumps(session_detail(page)["session_messages"])
    assert "clinic" not in shared and "The map is drawn." in shared
    mine = session_detail(page, private=True)["session_messages"]
    reply = next(turn for turn in mine if turn["id"] == "session-reply-1")
    assert reply["level"] == "sensitive"
    assert next(turn for turn in mine if turn["id"] == "session-reply-2")["level"] == ""


# ---- who typed it ----

def test_a_turn_sent_from_the_desktop_or_phone_app_is_the_owners(notebook):
    human = {"origin": {"kind": "human"}, "turnOrigin": "human"}
    write(notebook, "claude-code", "d1", [
        claude("Plan the pilot's second week", entrypoint="claude-desktop", promptSource="sdk", clientPlatform="desktop_app", **human),
        claude("Here is a plan.", role="assistant", stamp="2026-10-15T09:13:00Z"),
        claude("Shorter please", stamp="2026-10-15T09:14:00Z", entrypoint="sdk-cli", promptSource="sdk", clientPlatform="ios", **human),
        claude("Shorter.", role="assistant", stamp="2026-10-15T09:15:00Z")])
    report = import_sessions(notebook[0], now=NOW)
    assert report["imported"] == 1 and report["skipped"] == {}
    page, = pages(notebook[0]).values()
    assert "- Turns: 2" in page and "> Plan the pilot's second week" in page and "> Shorter please" in page


@pytest.mark.parametrize("fields", [
    {"entrypoint": "sdk-cli", "promptSource": "sdk"},                                  # claude -p from a script
    {"entrypoint": "sdk-cli", "promptSource": "sdk", "turnOrigin": "sdk"},
    {"entrypoint": "sdk-cli", "promptSource": "sdk", "origin": {"kind": "human"}},     # says human, names no client
    {"entrypoint": "cli", "promptSource": "system", "origin": {"kind": "task-notification"}, "clientPlatform": "ios"},
])
def test_a_prompt_a_program_sent_is_still_not_the_owners(notebook, fields):
    write(notebook, "claude-code", "p1", [claude("Schedule exactly one article", **fields),
                                         claude("Scheduled.", role="assistant")])
    assert import_sessions(notebook[0], now=NOW)["skipped"] == {"program_prompt": 1}
    assert not pages(notebook[0])


def test_a_compaction_summary_is_not_something_the_owner_typed(notebook):
    write(notebook, "claude-code", "s1", [
        claude("Keep the reader simple"), claude("Done.", role="assistant", stamp="2026-10-15T09:13:00Z"),
        claude("Summary of the conversation so far: the reader was simplified and a test added.",
               stamp="2026-10-15T09:14:00Z", isCompactSummary=True, isVisibleInTranscriptOnly=True),
        claude("Carry on", stamp="2026-10-15T09:15:00Z")])
    import_sessions(notebook[0], now=NOW)
    page, = pages(notebook[0]).values()
    assert "- Turns: 2" in page and "Summary of the conversation so far" not in page


# ---- one job is one page ----

def job(notebook, number, *, cwd="/work/orders", text=None, day=15):
    text = text or ("Process the incoming order and write the picking list.\n" + f"Order {number}: " + "line item. " * 120)
    return write(notebook, "codex", f"{number:04}-{number:08x}", [
        codex(text, stamp=f"2026-10-{day:02}T09:{number % 60:02}:00Z"),
        codex(f"Picking list {number} written.", role="assistant", stamp=f"2026-10-{day:02}T09:{number % 60:02}:30Z")],
        cwd=cwd)


def test_runs_of_one_prompt_are_one_page_that_says_how_often_it_ran(notebook):
    for number in range(1, 8):
        job(notebook, number, day=14 if number < 4 else 15)
    write(notebook, "codex", "9999-dddddddd", [codex("Why did order 3 fail?"), codex("It had no address.", role="assistant")],
          cwd="/work/orders")
    report = import_sessions(notebook[0], now=NOW)
    found = pages(notebook[0])
    assert len(found) == 2, sorted(found)
    kept = next(page for page in found.values() if "Process the incoming order" in page)
    assert "- Runs: 7 of this prompt in this folder, 2026-10-14 to 2026-10-15" in kept
    assert "Order 1:" in kept  # the first run is the page
    from connectonion.rem.sessions import reader_fields
    assert reader_fields(kept)["session_runs"] == 7 and reader_fields(found[next(r for r in found if "why-did" in r)])["session_runs"] == 0
    assert report["skipped"].get("repeated_job") == 6
    # A second import changes nothing, and a new run only moves the count.
    assert import_sessions(notebook[0], now=NOW)["imported"] == 0
    job(notebook, 8)
    import_sessions(notebook[0], now=NOW)
    found = pages(notebook[0])
    assert len(found) == 2 and any("- Runs: 8 of this prompt" in page for page in found.values())


def test_pages_already_written_for_a_job_leave_sessions_and_are_kept_in_the_archive(notebook):
    root = notebook[0]
    for number in range(1, 5):   # four runs: not yet a job, four pages
        job(notebook, number)
    import_sessions(root, now=NOW)
    assert len(pages(root)) == 4
    job(notebook, 5)             # the fifth makes it one
    import_sessions(root, now=NOW)
    assert len(pages(root)) == 1
    archived = [path for path in (root / ".state" / "archived").rglob("*.md")] if (root / ".state" / "archived").is_dir() else []
    assert len(archived) == 3
    index = read_json(state_path(root, "sessions.json"), {})
    assert sum(1 for entry in index["files"].values() if entry.get("record")) == 1


@pytest.mark.parametrize("change", ["short", "talked", "folders", "few"])
def test_what_a_person_does_is_never_folded(notebook, change):
    for number in range(1, 7):
        if change == "short":      # six sessions that all open with the same short line: a habit, not a template
            write(notebook, "codex", f"{number:04}-{number:08x}", [codex("continue"), codex("Done.", role="assistant")])
        elif change == "talked":   # he answered: it is a conversation
            path = job(notebook, number)
            path.write_text(path.read_text() + json.dumps(codex("And then?", stamp="2026-10-15T11:00:00Z")) + "\n")
        elif change == "folders":  # the same opening in six different folders
            job(notebook, number, cwd=f"/work/site-{number}")
        elif number < 5:           # four runs only
            job(notebook, number)
    import_sessions(notebook[0], now=NOW)
    assert len(pages(notebook[0])) == (4 if change == "few" else 6)


def test_compressing_the_first_run_keeps_one_job_and_all_counts(notebook):
    import zstandard

    root = notebook[0]
    paths = [job(notebook, number) for number in range(1, 7)]
    import_sessions(root, now=NOW)
    record, = pages(root)
    for path in paths[:2]:
        path.with_suffix(".jsonl.zst").write_bytes(zstandard.ZstdCompressor().compress(path.read_bytes()))
        path.unlink()
    job(notebook, 7)
    import_sessions(root, now=NOW)
    index = read_json(state_path(root, "sessions.json"), {})
    assert len(index["files"]) == 7
    assert index["files"][str(paths[0]) + ".zst"]["record"] == record
    assert "- Runs: 7 " in pages(root)[record]
    assert not import_sessions(root, now=NOW)["changed"]
