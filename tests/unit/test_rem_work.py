import base64
import json
import pytest
from connectonion.rem import work, task_records
from connectonion.rem.config import prepare
from connectonion.rem.files import RemError


def test_work_only_controls_owner_tasks(tmp_path):
    prepare(tmp_path)
    action = dict(action="create", key="a"*32, title="Test one")
    row = work.command(tmp_path, action)
    assert work.command(tmp_path, action) == row
    assert work.rows(tmp_path) == [row]
    for verb, done in [("finish", True), ("reopen", False)]:
        assert work.command(tmp_path, dict(action=verb, task=row["id"]))["done"] is done
    other = task_records.create(tmp_path, "unrelated")
    with pytest.raises(RemError):
        work.command(tmp_path, dict(action="finish", task=other["id"]))


def test_chat_files(tmp_path):
    data = base64.b64encode(b"test content").decode()
    for name in ("../file", ".env", "a/b", "test\nfile"):
        with pytest.raises(RemError):
            work.with_files(tmp_path, "hello", json.dumps([dict(name=name, data=data)]))
    prompt = work.with_files(tmp_path, "hello", json.dumps([dict(name="notes.txt", data=data)]))
    assert work.display(prompt) == "hello\n📎 notes.txt"
    assert next(tmp_path.rglob("notes.txt")).read_bytes() == b"test content"


def test_signed_work_requires_admin(tmp_path, monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from connectonion.network.host.ws_router import rem
    monkeypatch.setattr("connectonion.rem.reader.owner_changed", lambda root: None)
    prepare(tmp_path)
    replies = []
    async def capture(frame):
        replies.append(frame)
    routes = dict(rem_root=tmp_path, trust_agent=SimpleNamespace(is_admin=lambda address: address=="owner"))
    for who in ("guest", "owner"):
        conn = dict(authenticated=True, signed_commands=True, agent_address=who)
        msg = dict(request_id="1",type="REM_WORK",action="create",key="c"*32,title="Review plan")
        asyncio.run(rem.handle_rem_answer(msg, capture, conn, routes))
        assert replies[-1]["ok"] == (who=="owner")
        assert len(work.rows(tmp_path)) == int(who=="owner")
