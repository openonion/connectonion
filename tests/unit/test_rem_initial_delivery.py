"""Initial Bot delivery across storage, concurrent actions and Host restarts."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from connectonion.rem import bots, task_db, task_records, work
from connectonion.rem.config import prepare
from connectonion.rem.files import RemError, maintenance_lock


@pytest.fixture(params=["markdown", "sqlite"])
def root(request, tmp_path):
    prepare(tmp_path)
    if request.param == "sqlite":
        task_db.migrate(tmp_path, write=True)
    bots.provision(tmp_path)
    return tmp_path


def create(root, send, key="a"):
    return work.command(root, dict(action="compose", key=key*32, title="Write report", bot="bots/code"), send)


def test_crash_after_save_before_dispatch(root, monkeypatch):
    with monkeypatch.context() as m:
        def exit_before_call(*args, **kwargs):
            raise SystemExit()
        m.setattr(work, "_dispatch", exit_before_call)
        with pytest.raises(SystemExit):
            create(root, lambda *_: pytest.fail())
    row, = work.rows(root)
    assert row["delivery"] == "queued"
    calls = []
    for _ in range(2):
        work.retry_initial(root, lambda sid, text: calls.append((sid, text)) or True)
    assert len(calls) == 1 and calls[0][0] == "bot-code" and row["id"] in calls[0][1]
    assert create(root, lambda *_: pytest.fail())["sent"]


def test_busy_after_acceptance_repairs_projection_without_sending(root):
    locked, release = Event(), Event()
    def hold():
        with maintenance_lock(root):
            locked.set()
            release.wait(5)
    with ThreadPoolExecutor(max_workers=1) as pool:
        def receive(*args):
            pool.submit(hold)
            assert locked.wait(3)
            return True
        try:
            row = create(root, receive)
            assert row["sent"] and row["delivery"] == "accepted"
            assert work.rows(root)[0]["sent"]
        finally:
            release.set()
    for _ in range(2):
        work.retry_initial(root, lambda *_: pytest.fail())
    assert [e["verb"] for e in task_records.read(root,row["id"])["history"]] == ["create","hand"]


def test_ambiguous_delivery_is_never_replayed(root):
    def lost_ack(*args):
        raise OSError()
    row = create(root, lost_ack)
    assert row["delivery"] == "uncertain" and not row["sent"]
    work.retry_initial(root, lambda *_: pytest.fail())
    assert create(root, lambda *_: pytest.fail()) == row


def test_declined_task_retries_once_and_only_on_host_tick(root):
    row = create(root, lambda *_: False)
    assert row["delivery"] == "queued"
    assert create(root, lambda *_: pytest.fail()) == row
    calls = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _: work.retry_initial(root, lambda *a: calls.append(a) or True), range(2)))
    assert len(calls) == 1 and work.rows(root)[0]["sent"]


def test_tick_cannot_transfer_task_to_another_host_or_revoked_device(root):
    req = dict(action="compose", key="b"*32, title="Report", bot="bots/code")
    row = work.command(root, req, lambda *_: False, requester="phone", host="mac")
    calls = []
    def send(*args):
        calls.append(args)
        return True
    work.retry_initial(root, send, host="peer", authorized=lambda _: True)
    work.retry_initial(root, send, host="mac", authorized=lambda owner: owner == "other")
    work.retry_initial(root, send, host="mac")
    assert not calls
    work.retry_initial(root, send, host="mac", authorized=lambda owner: owner == "phone")
    assert len(calls) == 1 and row["id"] in calls[0][1]


def test_no_receipt_no_turn_and_malformed_receipt_preserves_list(root):
    row = create(root, lambda *_: False)
    path = work._receipt(root, row["id"])
    path.write_text("{")
    assert work.rows(root)[0]["delivery"] == "uncertain"
    work.retry_initial(root, lambda *_: pytest.fail())
    path.unlink()
    work.retry_initial(root, lambda *_: pytest.fail())
    assert work.rows(root)[0]["delivery"] == "uncertain"


def test_queued_task_completion_cancels_background_delivery(root):
    row = create(root, lambda *_: False)
    finished = work.command(root, dict(action="finish", task=row["id"]))
    assert finished["done"] and finished["delivery"] == "cancelled"
    work.retry_initial(root, lambda *_: pytest.fail())
    work.command(root, dict(action="reopen", task=row["id"]))
    work.retry_initial(root, lambda *_: pytest.fail())
    assert work.rows(root)[0]["delivery"] == "cancelled"


@pytest.mark.asyncio
async def test_real_retry_tick_with_guarded_receiver(root):
    from connectonion.network.host import rem_http
    from connectonion.rem.tasks import now
    calls = []
    def receive(sid, text, **kwargs):
        calls.append(sid)
        return True
    create(root, lambda *_: False)
    routes = dict(bot_turn=receive, ensure_bot_owner=lambda sid: None)
    tick = rem_http.approval_tick(root, None, None, None, routes=routes)
    await tick(now())
    assert not calls
    routes["ensure_bot_owner"] = lambda sid: "tester"
    await tick(now())
    await tick(now())
    assert calls == ["bot-code"] and work.rows(root)[0]["sent"]


@pytest.mark.parametrize("change", ["paused", "recreated"])
def test_retry_stays_bound_to_original_enabled_bot(root, change):
    create(root, lambda *_: False)
    old = bots.read_bot(root, "code")
    if change == "paused":
        bots.update_bot(root, "code", lambda bot: {**bot, "status": "disabled"})
    else:
        bots.bot_file(root, "code").unlink()
        bots.provision(root)
        assert bots.read_bot(root, "code")["id"] == old["id"]
    work.retry_initial(root, lambda *_: pytest.fail("task reached a different or unavailable Bot"))


def test_two_dispatchers_cannot_both_claim_the_same_row(root, monkeypatch):
    create(root, lambda *_: False)
    original = work._row
    snapshot, resume = Event(), Event()
    from threading import current_thread
    def pause_first(*args):
        row = original(*args)
        if current_thread().name.startswith("stale") and not snapshot.is_set():
            snapshot.set()
            resume.wait(5)
        return row
    monkeypatch.setattr(work, "_row", pause_first)
    calls = []
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="stale") as pool:
        stale = pool.submit(work.retry_initial, root, lambda *_: calls.append("duplicate") or True)
        assert snapshot.wait(3)
        def first(*args):
            calls.append("accepted")
            resume.set()
            stale.result(timeout=3)
            return True
        work.retry_initial(root, first)
    assert calls == ["accepted"]


def test_signed_delivery_retry_requires_the_original_admin(root, monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from connectonion.network.host import rem_http
    from connectonion.network.host.ws_router import rem
    from connectonion.rem.tasks import now
    monkeypatch.setattr("connectonion.rem.reader.owner_changed", lambda root: None)
    admins = {"phone"}
    calls, replies = [], []
    routes = dict(rem_root=root, initial_delivery_host="mac", trust_agent=SimpleNamespace(is_admin=admins.__contains__),
                  bot_turn=lambda *a, **kw: calls.append(a) or True, ensure_bot_owner=lambda sid: None)
    async def capture(frame):
        replies.append(frame)
    msg = dict(request_id="req", type="REM_WORK", action="compose", key="b"*32,
               title="Write report", bot="bots/code", requester="other")
    conn = dict(authenticated=True, signed_commands=True, agent_address="phone")
    asyncio.run(rem.handle_rem_answer(msg, capture, conn, routes))
    assert replies[-1]["result"]["delivery"] == "queued"
    admins.clear()
    routes["ensure_bot_owner"] = lambda sid: "other"
    tick = rem_http.approval_tick(root, None, None, None, routes=routes)
    asyncio.run(tick(now()))
    assert not calls
    admins.add("phone")
    asyncio.run(tick(now()))
    assert len(calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["revoke", "replace"])
async def test_receiver_checks_again_after_host_claim(root, change):
    from types import SimpleNamespace
    from connectonion.network.host import rem_http
    from connectonion.rem.tasks import now
    admins = {"phone"}
    calls = []
    def ensure(sid):
        if change == "revoke":
            admins.clear()
        else:
            bots.update_bot(root, "code", lambda bot: {**bot, "delivery_instance": "different"})
        return "tester"
    req = dict(action="compose", key="c"*32, title="Report", bot="bots/code")
    work.command(root, req, lambda *_: False, requester="phone", host="mac")
    routes = dict(rem_root=root, initial_delivery_host="mac", trust_agent=SimpleNamespace(is_admin=admins.__contains__),
                  bot_turn=lambda *a, **kw: calls.append(a) or True, ensure_bot_owner=ensure)
    await rem_http.approval_tick(root, None, None, None, routes=routes)(now())
    assert not calls
    assert work.rows(root)[0]["delivery"] == "queued"


def test_receiver_receipt_survives_lost_response(root):
    def accepted_without_reply(sid, prompt, verify, acknowledge):
        assert verify("", None)
        acknowledge()
        raise OSError("lost reply")
    row = create(root, work.InitialSender(accepted_without_reply))
    assert row["sent"] and row["delivery"] == "accepted"
    work.retry_initial(root, lambda *_: pytest.fail())
    assert work.rows(root)[0]["sent"]


def test_receiver_can_acknowledge_with_one_host_worker(root):
    import asyncio
    from connectonion.network.host import rem_http

    async def submit():
        loop = asyncio.get_running_loop()
        loop.set_default_executor(ThreadPoolExecutor(max_workers=1))
        routes = dict(rem_root=root, ensure_bot_owner=lambda _: "tester", bot_turn=lambda *a, **kw: True)
        sender = work.InitialSender(rem_http.local_bot_sender(routes))
        row = await asyncio.wait_for(asyncio.to_thread(create, root, sender), timeout=3)
        assert row["sent"]

    asyncio.run(submit())


def test_personal_request_identity_survives_lost_reply(root):
    first = create(root, lambda *_: True, "a")
    second = create(root, lambda *_: True, "b")
    assert first["request_key"] == "a" * 32
    assert {row["request_key"]: row["id"] for row in work.rows(root)} == {
        "a" * 32: first["id"], "b" * 32: second["id"]}
