"""`co rem capture` runs as the PreCompact / SessionEnd hook itself (#1520).

Both Claude Code and Codex hand a hook its event as JSON on stdin with
`transcript_path`. Before this, capture took only a FILE argument, so the hook
could not be wired without a wrapper script that parsed that JSON.
"""
import json

import pytest
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.rem.capture import capture, hook_transcript, pending
from connectonion.rem.source import parse_session_source
from connectonion.rem.files import Notebook, RemError


def _claude_transcript(path):
    def row(kind, content, **extra):
        return {"type": kind, "sessionId": "s1", "cwd": "/work/tide", "entrypoint": "cli",
                "timestamp": "2026-11-20T10:00:00Z", "message": {"role": kind, "content": content}, **extra}
    rows = [row("user", "Ship the cache fix in 1.9.7, not 1.10"),
            row("assistant", [{"type": "text", "text": "Done."}]),
            row("user", "Sidechain summary", isCompactSummary=True, isSidechain=True)]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path


def test_precompact_payload_on_stdin_queues_the_users_words(tmp_path):
    Notebook(tmp_path / "nb").write("projects/a.md", "# A\n")
    transcript = _claude_transcript(tmp_path / "s1.jsonl")
    payload = json.dumps({"session_id": "s1", "transcript_path": str(transcript), "cwd": "/work/tide",
                          "hook_event_name": "PreCompact", "trigger": "auto", "custom_instructions": ""})
    args = ["rem", "--root", str(tmp_path / "nb"), "--json", "capture", "--source", "claude-code"]

    result = CliRunner().invoke(app, args, input=payload)
    assert result.exit_code == 0, result.output
    # SessionEnd on the same file afterwards adds nothing twice.
    again = CliRunner().invoke(app, [*args[:-2], "--source", "claude-code"], input=payload)
    assert again.exit_code == 0, again.output

    transcript.unlink()  # the tool deletes its transcript; the queue keeps the words
    items = pending(tmp_path / "nb", [], 20, 100000)
    assert [(i["role"], i["text"]) for i in items] == [("user", "Ship the cache fix in 1.9.7, not 1.10")]
    assert items[0]["project"] == "/work/tide"


@pytest.mark.parametrize("payload", ["not json", "[]", "{}", '{"transcript_path": null}'])
def test_hook_input_without_a_transcript_is_refused(payload):
    with pytest.raises(RemError, match="transcript_path|not JSON"):
        hook_transcript(payload)


def test_hook_failure_exits_non_blocking(tmp_path):
    """Exit 2 would block compaction in Claude Code; a bad payload must not do that."""
    Notebook(tmp_path).write("projects/a.md", "# A\n")
    result = CliRunner().invoke(app, ["rem", "--root", str(tmp_path), "--json", "capture", "--source", "claude-code"],
                                input="{}")
    assert result.exit_code == 1, result.output


SUMMARY = """This session is being continued from a previous conversation that ran out of context.
1. Primary Request and Intent:
   Ship the prompt-cache fix in 1.9.7.
6. All user messages:
   - "Ship the cache fix in 1.9.7, not 1.10"
7. Pending Tasks:
   - Open the draft PR.
"""


def _row(kind, content, **extra):
    return {"type": kind, "sessionId": "s1", "cwd": "/work/tide", "entrypoint": "cli",
            "timestamp": "2026-11-20T10:00:00Z", "message": {"role": kind, "content": content}, **extra}


def _compaction(trigger, text, stamp):
    """What Claude Code appends when it compacts: a boundary row, then the summary row."""
    return [{"type": "system", "subtype": "compact_boundary", "sessionId": "s1", "timestamp": stamp,
             "compactMetadata": {"trigger": trigger, "preTokens": 150000}},
            _row("user", text, isCompactSummary=True, isVisibleInTranscriptOnly=True, timestamp=stamp)]


def _append(path, rows):
    with path.open("a") as out:
        out.write("".join(json.dumps(r) + "\n" for r in rows))


def _hook(root, transcript, event, trigger="manual"):
    payload = json.dumps({"session_id": "s1", "transcript_path": str(transcript), "hook_event_name": event,
                          "trigger": trigger})
    result = CliRunner().invoke(app, ["rem", "--root", str(root), "--json", "capture", "--source", "claude-code"],
                                input=payload)
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


def _lanes(root):
    items = pending(root, [], 50, 10 ** 6)
    return ([i for i in items if i["role"] == "user"], [i for i in items if i["role"] == "model-summary"])


def test_precompact_then_postcompact_yields_one_summary_with_provenance(tmp_path):
    root, transcript = tmp_path / "nb", tmp_path / "s1.jsonl"
    Notebook(root).write("projects/a.md", "# A\n")
    _append(transcript, [_row("user", "Ship the cache fix in 1.9.7, not 1.10")])
    _hook(root, transcript, "PreCompact")
    _append(transcript, _compaction("manual", SUMMARY, "2026-11-20T11:00:00Z"))
    _hook(root, transcript, "PostCompact")
    _hook(root, transcript, "SessionEnd")  # the same event seen again adds nothing

    users, summaries = _lanes(root)
    assert [u["text"] for u in users] == ["Ship the cache fix in 1.9.7, not 1.10"]
    assert len(summaries) == 1
    summary = summaries[0]
    assert (summary["tool"], summary["session_id"], summary["trigger"], summary["timestamp"]) == (
        "claude-code", "s1", "manual", "2026-11-20T11:00:00Z")
    assert summary["source"].startswith("model-summary:claude-code:s1:")
    # Never the owner's words: no session-citation reader resolves it to the user.
    assert parse_session_source(summary["source"]) is None
    assert "not the user's words" in summary["note"]
    # Supplementary: the raw messages are queued, so the restated copy is dropped.
    assert "All user messages" not in summary["text"] and "Open the draft PR" in summary["text"]
    assert not any("continued from a previous" in u["text"] for u in users)


def test_each_compaction_is_its_own_record_and_earlier_ones_stay(tmp_path):
    root, transcript = tmp_path / "nb", tmp_path / "s1.jsonl"
    Notebook(root).write("projects/a.md", "# A\n")
    _append(transcript, [_row("user", "Ship it")] + _compaction("auto", "First summary", "2026-11-20T11:00:00Z"))
    capture(root, transcript, "claude-code")
    first = _lanes(root)[1]
    _append(transcript, _compaction("manual", "Second summary", "2026-11-20T12:00:00Z"))
    capture(root, transcript, "claude-code")
    summaries = _lanes(root)[1]
    assert [(s["text"], s["trigger"]) for s in summaries] == [("First summary", "auto"), ("Second summary", "manual")]
    assert summaries[0] == first[0]


def test_summary_without_a_session_id_is_refused(tmp_path):
    root, transcript = tmp_path / "nb", tmp_path / "x.jsonl"
    Notebook(root).write("projects/a.md", "# A\n")
    rows = [{k: v for k, v in r.items() if k != "sessionId"} for r in _compaction("auto", SUMMARY, "2026-11-20T11:00:00Z")]
    _append(transcript, rows)
    result = capture(root, transcript, "claude-code")
    assert result["summaries"] == 0 and result["skipped"] >= 1
    assert _lanes(root) == ([], [])


def test_hook_trigger_is_used_when_no_boundary_row_names_one(tmp_path):
    root, transcript = tmp_path / "nb", tmp_path / "s1.jsonl"
    Notebook(root).write("projects/a.md", "# A\n")
    _append(transcript, [_row("user", "This session is being continued: done.", isCompactSummary=True)])
    _hook(root, transcript, "PostCompact", trigger="auto")
    assert [s["trigger"] for s in _lanes(root)[1]] == ["auto"]
