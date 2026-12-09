"""Fast local transcript capture; no model, network, or maintenance lock."""

import hashlib
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from .files import RemError, read_json, state_path, write_json
from .source import KINDS, SKIPPED, UNFAMILIAR, _verify_prefix, automated, rem_task, session_source, timestamp

# The summary Claude Code writes when it compacts a session (#1520): a second lane
# beside the user's own messages, never mixed with it. Its source id has its own
# kind, so nothing that resolves a `claude-code:` citation to the owner's words
# (decision authorship, investigation, project pages) ever reads it as theirs.
# Codex's compaction summary is encrypted in the rollout, so there is none to keep.
MODEL_SUMMARY = "model-summary"
SUMMARY_NOTE = ("Written by the coding tool's model when it compacted this session: a paraphrase, "
                "not the user's words. Cite it as a model-written summary with lower confidence; "
                "never rest a fact on it alone when the user's own messages cover it.")
MAX_SUMMARY_CHARS = 16000
# Claude Code's compaction prompt has a section restating every user message. When
# those messages are already queued it is a second transcript, not a conclusion.
RESTATED_USER_MESSAGES = re.compile(r"(?ms)^[ \t]*\d+\.\s*All user messages:?.*?(?=^[ \t]*\d+\.\s+\S|\Z)")


def summary_source(tool: str, session: str, offset: int) -> str:
    return f"{MODEL_SUMMARY}:{tool}:{session}:{offset}"


def _compact_summary(row: dict, tool: str, session, offset: int, trigger, raw_queued: bool):
    """The record for one compaction's summary row, None if not one, SKIPPED if refused."""
    if not row.get("isCompactSummary"):
        return None
    if row.get("isSidechain") or rem_task(row.get("cwd")) or automated(row):
        return SKIPPED
    content = (row.get("message") or {}).get("content")
    if isinstance(content, list):
        content = "\n".join(p["text"] for p in content if isinstance(p, dict) and isinstance(p.get("text"), str))
    if not session or not tool or not isinstance(content, str) or not content.strip():
        return SKIPPED  # refuse rather than guess whose session or which tool
    if raw_queued:
        content = RESTATED_USER_MESSAGES.sub("", content)
    timestamp(row.get("timestamp"))
    return {"role": MODEL_SUMMARY, "text": content.strip()[:MAX_SUMMARY_CHARS], "note": SUMMARY_NOTE,
            "source": summary_source(tool, session, offset), "tool": tool, "session_id": session,
            "trigger": trigger or "unknown", "timestamp": row["timestamp"], "project": row.get("cwd", "")}


def _boundary_trigger(row: dict):
    """The trigger Claude Code records on the compact_boundary row it writes before the summary."""
    if row.get("type") == "system" and row.get("subtype") == "compact_boundary":
        metadata = row.get("compactMetadata")
        return (metadata.get("trigger") if isinstance(metadata, dict) else None) or "unknown"
    return None


def read_hook(payload: str) -> tuple[Path, str | None]:
    """The transcript and compaction trigger a Claude Code or Codex hook gives on stdin."""
    try:
        data = json.loads(payload)
    except ValueError as error:
        raise RemError("Capture hook input is not JSON; pass the session FILE instead") from error
    path = data.get("transcript_path") if isinstance(data, dict) else None
    if not isinstance(path, str) or not path:
        raise RemError("Capture hook input names no transcript_path; pass the session FILE instead")
    trigger = data.get("trigger")
    return Path(path).expanduser().resolve(), trigger if isinstance(trigger, str) and trigger else None


def hook_transcript(payload: str) -> Path:
    """The transcript a PreCompact / PostCompact / SessionEnd hook names on stdin (#1520)."""
    return read_hook(payload)[0]


def capture(root: Path, transcript: Path, kind: str, *, seconds: float = .5, trigger: str | None = None) -> dict:
    if kind not in KINDS or transcript.is_symlink() or not transcript.is_file():
        raise RemError("Capture requires a regular Codex or Claude Code transcript")
    key = hashlib.sha256(str(transcript.resolve()).encode()).hexdigest()
    cursor_path = state_path(root, f"capture-cursors/{key}.json")
    cursor = read_json(cursor_path, {})
    offset = cursor.get('offset', 0)
    if transcript.stat().st_size < offset:
        raise RemError("Capture transcript was truncated; retained queue is unchanged")
    deadline, count, skipped, summaries = time.monotonic() + seconds, 0, 0, 0
    boundary, users = cursor.get('trigger'), cursor.get('user_messages', 0)
    with transcript.open('rb') as source:
        first = json.loads(source.readline())
        meta = KINDS[kind]['meta'](first)
        if meta.get('skip'):
            return {'captured': 0, 'skipped': True}
        source.seek(0)
        digest = _verify_prefix(source, offset, cursor.get("digest"))
        while time.monotonic() < deadline:
            start = source.tell()
            line = source.readline()
            if not line or not line.endswith(b'\n'):
                break
            try:
                row = json.loads(line)
                boundary = _boundary_trigger(row) or boundary
                item = _compact_summary(row, kind, row.get('sessionId') or meta.get('id'), start,
                                        boundary or trigger, users > 0) if kind == 'claude-code' else None
                if item and item is not SKIPPED:
                    boundary = None  # one record per compaction; the next one brings its own boundary
                elif item is None:
                    item = KINDS[kind]['message'](row, datetime.min.replace(tzinfo=timezone.utc), meta)
            except (ValueError, TypeError, AttributeError) as error:
                raise RemError("Malformed transcript; already captured records remain available") from error
            if item is SKIPPED or item is UNFAMILIAR:
                skipped += 1
            elif item and item.get('role') == MODEL_SUMMARY:
                path = state_path(root, f"capture-queue/{hashlib.sha256(item['source'].encode()).hexdigest()}.json")
                if read_json(path, {}).get('text') not in (None, item['text']):
                    raise RemError(f"Captured compaction summary has conflicting content: {item['source']}")
                if not path.exists():
                    write_json(path, item)
                    summaries += 1
            elif item:
                users += 1
                session = item.pop('session', None) or meta.get('id') or transcript.name
                project = item.pop('cwd', None) or meta.get('cwd', '')
                item.update(source=session_source(kind, session, start, item['text']), project=project,
                            reference=transcript.as_uri())
                identity = hashlib.sha256(item['source'].encode()).hexdigest()
                path = state_path(root, f'capture-queue/{identity}.json')
                previous = read_json(path, {})
                if previous and (previous.get('source') != item['source'] or previous.get('text') != item['text']):
                    raise RemError(f"Captured session citation has conflicting content: {item['source']}")
                if not previous:
                    write_json(path, item)
                    count += 1
            digest.update(line)
            offset = source.tell()
    write_json(cursor_path, {'offset': offset, 'digest': digest.hexdigest(), 'trigger': boundary,
                             'user_messages': users})
    return {'captured': count, 'summaries': summaries, 'skipped': skipped, 'offset': offset,
            'remaining_bytes': transcript.stat().st_size - offset}


def pending(root: Path, processed: list[str], max_items: int, max_chars: int) -> list[dict]:
    result, used = [], 0
    rows = [read_json(state_path(root, f'capture-queue/{path.name}'), {})
            for path in state_path(root, 'capture-queue').glob('*.json')]
    for row in sorted(rows, key=lambda r: (r['timestamp'], r['source'])):
        if row['source'] in processed:
            continue
        size = len(json.dumps(row, ensure_ascii=False))
        if len(result) >= max_items or used + size > max_chars:
            break
        result.append(row)
        used += size
    return result
