"""Fast local transcript capture; no model, network, or maintenance lock."""

import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from .files import RemError, read_json, state_path, write_json
from .source import KINDS, SKIPPED, UNFAMILIAR, _verify_prefix, automated, rem_task, session_source

# The summary Claude Code writes when it compacts a session (#1520). Kept, but as
# the model's paraphrase, never as the user's words: its own role says so. Codex's
# compaction summary is encrypted in the rollout, so there is none to keep.
MODEL_SUMMARY = "model-summary"
SUMMARY_NOTE = ("Written by the coding tool's model when it compacted this session: "
                "a paraphrase, not the user's words. Prefer the user's own messages.")
MAX_SUMMARY_CHARS = 16000


def _compact_summary(row: dict) -> dict | None:
    if not row.get("isCompactSummary") or row.get("isSidechain") or rem_task(row.get("cwd")) or automated(row):
        return None
    content = (row.get("message") or {}).get("content")
    if isinstance(content, list):
        content = "\n".join(p["text"] for p in content if isinstance(p, dict) and isinstance(p.get("text"), str))
    if not isinstance(content, str) or not content.strip():
        return None
    return {"role": MODEL_SUMMARY, "text": content[:MAX_SUMMARY_CHARS], "note": SUMMARY_NOTE,
            "timestamp": row["timestamp"], "cwd": row.get("cwd", ""), "session": row.get("sessionId")}


def hook_transcript(payload: str) -> Path:
    """The transcript a PreCompact / SessionEnd hook names on stdin (#1520).

    Claude Code and Codex both hand their hook a JSON object carrying
    `transcript_path`, so the hook command needs no wrapper script to find it.
    """
    try:
        data = json.loads(payload)
    except ValueError as error:
        raise RemError("Capture hook input is not JSON; pass the session FILE instead") from error
    path = data.get("transcript_path") if isinstance(data, dict) else None
    if not isinstance(path, str) or not path:
        raise RemError("Capture hook input names no transcript_path; pass the session FILE instead")
    return Path(path).expanduser().resolve()


def capture(root: Path, transcript: Path, kind: str, *, seconds: float = .5) -> dict:
    if kind not in KINDS or transcript.is_symlink() or not transcript.is_file():
        raise RemError("Capture requires a regular Codex or Claude Code transcript")
    key = hashlib.sha256(str(transcript.resolve()).encode()).hexdigest()
    cursor_path = state_path(root, f"capture-cursors/{key}.json")
    cursor = read_json(cursor_path, {})
    offset = cursor.get('offset', 0)
    if transcript.stat().st_size < offset:
        raise RemError("Capture transcript was truncated; retained queue is unchanged")
    deadline, count, skipped = time.monotonic() + seconds, 0, 0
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
                item = (kind == 'claude-code' and _compact_summary(row)) or \
                    KINDS[kind]['message'](row, datetime.min.replace(tzinfo=timezone.utc), meta)
            except (ValueError, TypeError, AttributeError) as error:
                raise RemError("Malformed transcript; already captured records remain available") from error
            if item is SKIPPED or item is UNFAMILIAR:
                skipped += 1
            elif item:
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
    write_json(cursor_path, {'offset': offset, 'digest': digest.hexdigest()})
    return {'captured': count, 'skipped': skipped, 'offset': offset,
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
