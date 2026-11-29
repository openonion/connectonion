"""`co rem capture` runs as the PreCompact / SessionEnd hook itself (#1520).

Both Claude Code and Codex hand a hook its event as JSON on stdin with
`transcript_path`. Before this, capture took only a FILE argument, so the hook
could not be wired without a wrapper script that parsed that JSON.
"""
import json

import pytest
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.rem.capture import hook_transcript, pending
from connectonion.rem.files import Notebook, RemError


def _claude_transcript(path):
    def row(kind, content, **extra):
        return {"type": kind, "sessionId": "s1", "cwd": "/work/tide", "entrypoint": "cli",
                "timestamp": "2026-11-20T10:00:00Z", "message": {"role": kind, "content": content}, **extra}
    rows = [row("user", "Ship the cache fix in 1.9.7, not 1.10"),
            row("assistant", [{"type": "text", "text": "Done."}]),
            # The tool's own compaction summary: kept, but as the model's paraphrase.
            row("user", "This session is being continued from a previous conversation. Decided: ship in 1.9.7.",
                isCompactSummary=True),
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
    assert [(i["role"], i["text"]) for i in items] == [
        ("user", "Ship the cache fix in 1.9.7, not 1.10"),
        ("model-summary", "This session is being continued from a previous conversation. Decided: ship in 1.9.7.")]
    assert all(i["project"] == "/work/tide" for i in items)
    assert "not the user's words" in items[1]["note"]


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
