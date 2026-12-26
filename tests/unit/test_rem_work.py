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


def test_handoff_is_bound_to_one_record(tmp_path):
    from connectonion.rem import bots
    from connectonion.rem.files import Notebook
    prepare(tmp_path)
    bots.provision(tmp_path)
    Notebook(tmp_path).write("people/ada.md", "# Ada")
    calls = []
    request = dict(action="compose", key="b"*32, title="Review", bot="bots/research",
                   refs='["people/ada.md"]', planned="2026-12-21T15:00", notes="Include evidence")
    def submit(sid, prompt):
        calls.append((sid, prompt))
        return True
    for _ in range(2):
        result = work.command(tmp_path, request, submit)
        assert result["sent"] and result["bot"] == request["bot"]
    assert len(calls) == 1 and calls[0][0] == "bot-research"
    assert all(v in calls[0][1] for v in ("Review", result["id"], "people/ada.md", request["notes"], request["planned"]))
    assert task_records.read(tmp_path, result["id"])["about"] == ["people/ada.md"]
    with pytest.raises(RemError):
        work.command(tmp_path, dict(request, bot="bots/code"), submit)
    with pytest.raises(RemError):
        work.command(tmp_path, dict(request, key="c"*32, refs='["../private"]'), submit)
    assert len(calls) == 1


def test_failed_handoff_not_resent(tmp_path):
    from connectonion.rem import bots
    prepare(tmp_path)
    bots.provision(tmp_path)
    request = dict(action="compose", key="d"*32, title="Test", bot="bots/code")
    assert not work.command(tmp_path, request, lambda *_: False)["sent"]
    assert not work.command(tmp_path, request, lambda *_: pytest.fail())["sent"]
    assert not work.rows(tmp_path)[0]["sent"]


def test_short_maintenance_does_not_lose_task(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from connectonion.rem.files import maintenance_lock
    prepare(tmp_path)
    started = Event()

    def create():
        started.set()
        return work.command(tmp_path, dict(action="create", key="c" * 32, title="Check"))

    with ThreadPoolExecutor(max_workers=1) as pool:
        with maintenance_lock(tmp_path):
            result = pool.submit(create)
            assert started.wait(2)
            assert not result.done()
        assert result.result(timeout=5)["title"] == "Check"


def test_same_title_receipts_preserve_distinct_creation_keys(tmp_path):
    from connectonion.rem import bots, reader_api

    prepare(tmp_path)
    bots.provision(tmp_path)
    sent = []

    def deliver(session, prompt):
        sent.append(session)
        return True

    first = dict(action="compose", key="a"*32, title="Weekly report", bot="bots/research")
    second = dict(first, key="b"*32)
    work.command(tmp_path, first, deliver)  # The response never reaches this phone.
    work.command(tmp_path, second, deliver)
    rows = reader_api.read(tmp_path, "todo", {}, remote=True)["personal"]
    assert len(rows) == 2
    by_key = {row["request_key"]: row["id"] for row in rows}
    assert by_key[first["key"]] != by_key[second["key"]]
    replay = work.command(tmp_path, first, deliver)
    assert replay["request_key"] == first["key"]
    assert replay["id"] == by_key[first["key"]]
    assert sent == ["bot-research", "bot-research"]

@pytest.mark.parametrize("kind,code", [
    ("ASRUnavailable", "asr_unavailable"), ("ASRLoginRequired", "asr_login"), ("ASRError", "asr_invalid")
])
def test_signed_transcription_failure_is_scoped(tmp_path, monkeypatch, kind, code):
    import asyncio
    from types import SimpleNamespace
    from connectonion import audio_asr
    from connectonion.network.host.ws_router import rem

    def transcribe(path):
        raise getattr(audio_asr, kind)("private upstream details")

    replies = []
    async def capture(frame):
        replies.append(frame)

    monkeypatch.setattr(audio_asr, "asr", transcribe)
    routes = dict(rem_root=tmp_path, trust_agent=SimpleNamespace(is_admin=lambda address: address == "owner"))
    conn = dict(authenticated=True, signed_commands=True, agent_address="owner")
    msg = dict(request_id="1", type="REM_WORK", action="transcribe",
               audio=base64.b64encode(b"0000ftypdata").decode())
    asyncio.run(rem.handle_rem_answer(msg, capture, conn, routes))
    assert replies[0]["code"] == code and not replies[0]["ok"]
    assert "private" not in str(replies)


def test_voice_notes_round_trip(tmp_path):
    prepare(tmp_path)
    notes = "1. Check room\n2. Call back"
    action = dict(action="compose", key="a"*32, title="Visit", notes=notes)
    row = work.command(tmp_path, action)
    assert work.rows(tmp_path)[0]["notes"] == notes
    assert work.command(tmp_path, action) == row


def test_task_outline_is_opt_in_and_cannot_change_actions(tmp_path, monkeypatch):
    from connectonion import audio_asr
    from connectonion.rem import task_outline
    speech = "看看邮件。不要发送。"
    monkeypatch.setattr(audio_asr, "asr", lambda path: {"text": speech})
    request = dict(action="transcribe", audio=base64.b64encode(b"0000ftypdata").decode())
    assert work.command(tmp_path, request) == {"text": speech}
    request["purpose"] = "task"
    monkeypatch.setattr(task_outline, "_suggest", lambda text: dict(
        title="处理邮件", points=["看看邮件。", "不要发送。"], bot="other"))
    result = work.command(tmp_path, request)
    assert result == dict(text=speech, outlineTitle="处理邮件", outlineNotes="1. 看看邮件。\n2. 不要发送。")
    monkeypatch.setattr(task_outline, "_suggest", lambda text: dict(title="发送", points=["发送"]))
    assert work.command(tmp_path, request)["outlineNotes"] == result["outlineNotes"]


@pytest.mark.parametrize("separator", ["",",","，","。"])
def test_offline_outline_splits_spoken_transitions(monkeypatch, separator):
    from connectonion.rem import task_outline

    def offline(text):
        raise TimeoutError()

    monkeypatch.setattr(task_outline, "_suggest", offline)
    points = ["今天需要整理会议记录", "然后核对下周的日期", "最后列出需要跟进的三件事。"]
    result = task_outline.outline(separator.join(points))
    assert result["outlineTitle"] == points[0]
    assert len(result["outlineNotes"].splitlines()) == 3


@pytest.mark.parametrize("names", [("Plan.txt", "plan.txt"), ("café", "cafe\u0301")])
def test_mac_attachment_collisions(tmp_path, names):
    files = [dict(name=name, data="YQ==") for name in names]
    with pytest.raises(RemError):
        work.with_files(tmp_path, "Review", json.dumps(files))
    assert not list(tmp_path.rglob("chat-files"))


def test_attachment_budget(tmp_path):
    files = [dict(name="one", data=base64.b64encode(b"x" * 2999999).decode()),
             dict(name="two", data="YWI=")]
    with pytest.raises(RemError):
        work.with_files(tmp_path, "Review", json.dumps(files))
    assert not list(tmp_path.rglob("chat-files"))
    files[-1]["data"] = "YQ=="
    prompt = work.with_files(tmp_path, "Review", json.dumps(files))
    assert work.display(prompt) == "Review\n📎 one\n📎 two"


def test_interrupted_batch_is_removed(tmp_path, monkeypatch):
    from pathlib import Path
    original = Path.open
    def write(path, mode="r", *args, **kwargs):
        if path.name == "two" and mode == "xb":
            raise OSError("no space")
        return original(path, mode, *args, **kwargs)
    monkeypatch.setattr(Path, "open", write)
    with pytest.raises(OSError, match="no space"):
        work.with_files(tmp_path, "Review", json.dumps([
            dict(name=name, data="YQ==") for name in ("one", "two")]))
    assert not list(next(tmp_path.rglob("chat-files")).iterdir())


def test_outline_refuses_reversed_restrictions(monkeypatch):
    from connectonion.rem import task_outline
    monkeypatch.setattr(task_outline, "_suggest", lambda *a, **k: dict(
        title="处理草稿", points=["发送，不要保存。"]))
    assert task_outline.summarize("1. 不要发送，只能保存。") == {}


def test_voice_timeout_prefers_the_question_over_reply_format(monkeypatch):
    from connectonion.rem import task_outline

    def unavailable(*args, **kwargs):
        raise TimeoutError()

    monkeypatch.setattr(task_outline, "_suggest", unavailable)
    raw = ("呃我现在有一个想法，就是首页呢，按钮太多了，有添加任务，有日历，还有设置，用户很难第一眼看清应该先点哪里。"
           "然后这个事情啊，麻烦你咨询一下产品大师 product，首页应该怎么精简按钮？等他回答后，给我一句话的建议，不要执行任何其他操作。")
    voice = task_outline.outline(raw)
    task = task_outline.format_intake(voice["outlineTitle"], voice["outlineNotes"])
    assert voice["outlineTitle"] == task["display_title"] == "首页应该怎么精简按钮？"
    assert "不要执行任何其他操作" in task["outline"]


def test_split_edit_after_durable_recognition(tmp_path, monkeypatch):
    from connectonion import audio_asr
    from connectonion.rem import task_outline

    speech = "Check date. Book room."
    uploads, edits = [], []
    monkeypatch.setattr(audio_asr, "asr", lambda path: uploads.append(path) or {"text": speech})
    def suggest(text, **kwargs):
        edits.append(text)
        return {"title":"Plan meeting", "points":["Check date.", "Book room."]}
    monkeypatch.setattr(task_outline, "_suggest", suggest)
    request = dict(action="transcribe", purpose="task", split="1",
                   audio=base64.b64encode(b"0000ftypdata").decode())
    result = work.command(tmp_path, request, requester="phone")
    assert not edits and result["text"] == speech
    edit = dict(action="outline_task", ticket=result["outlineTicket"], text=speech)
    for root, owner, content in [(tmp_path/"other", "phone", speech),
                                 (tmp_path, "second", speech), (tmp_path, "phone", "New instructions")]:
        fallback = work.command(root, dict(edit, text=content), requester=owner)
        assert fallback["outlineTitle"] != "Plan meeting"
        assert not edits
    formatted = work.command(tmp_path, edit, requester="phone")
    assert formatted["outlineTitle"] == "Plan meeting"
    assert formatted == work.command(tmp_path, edit, requester="phone")
    assert len(uploads) == len(edits) == 1
    assert not work.rows(tmp_path)


def test_duplicate_outline_while_editor_busy(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from connectonion.rem import task_dictation, task_outline

    entered, release = Event(), Event()
    edits = []
    def suggest(text, **kwargs):
        edits.append(text)
        entered.set()
        assert release.wait(5)
        return {"title":"Plan meeting", "points":[text]}
    monkeypatch.setattr(task_outline, "_suggest", suggest)
    raw = "Book room."
    ticket = task_dictation.recognize(tmp_path, "phone", raw)
    edit = dict(action="outline_task", ticket=ticket, text=raw)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(work.command, tmp_path, edit, requester="phone")
        assert entered.wait(5)
        second = pool.submit(work.command, tmp_path, edit, requester="phone")
        release.set()
        assert first.result() == second.result()
    assert edits == [raw]
    assert work.rows(tmp_path) == []
