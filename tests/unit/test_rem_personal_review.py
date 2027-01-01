"""Cross-client acceptance of completed, owner-only Bot work."""
from types import SimpleNamespace

import pytest

from connectonion.rem import bots, task_db, task_questions, task_records, work
from connectonion.rem.config import prepare
from connectonion.rem.files import RemError, state_path, write_json


@pytest.fixture(params=["markdown", "sqlite"])
def case(request, tmp_path):
    prepare(tmp_path)
    if request.param == "sqlite":
        task_db.migrate(tmp_path, write=True)
    bots.provision(tmp_path)
    state = SimpleNamespace(root=tmp_path, turns=[], messages=[], registry={})

    def create(key):
        def send(sid, prompt):
            state.turns.append(sid)
            state.messages.extend([dict(role="user", content=prompt),
                                   dict(role="assistant", content="Report " + key)])
            return True
        return work.command(tmp_path, dict(action="compose", key=key*32, title="Report",
                                           bot="bots/code"), send)["id"]
    state.create = create
    state.task = create("a")
    state.record = SimpleNamespace(status="done", session={"messages": state.messages})
    state.storage = {"bot-code": state.record}

    def run(action="review", revision=None, task=None):
        return work.command(tmp_path, dict(action=action, task=task or state.task, revision=revision),
                            storage=state.storage, registry=state.registry)
    state.run = run
    return state


def test_complete_reopen_and_retry_do_not_submit(case):
    assert work.rows(case.root)[0]["reviewable"] is True
    read = case.run()
    assert read["action"] == "finish" and read["response"] == "Report a"
    assert not work.rows(case.root)[0]["done"]
    finish = lambda: case.run("finish", read["revision"])
    assert finish()["done"] and finish()["done"]
    assert work.rows(case.root)[0]["done"]
    review = case.run()
    assert review["action"] == "reopen"
    assert not case.run("reopen", review["revision"])["done"]
    with pytest.raises(RemError):
        finish()
    assert case.turns == ["bot-code"]
    assert [e["verb"] for e in task_records.read(case.root, case.task)["history"]] == [
        "create", "hand", "done", "reopen"]


@pytest.mark.parametrize("change", ["busy", "approval", "question", "external", "new_turn",
                                     "failed", "missing", "another_bot_instance"])
def test_old_client_cannot_skip_review(case, change):
    revision = case.run()["revision"]
    if change == "busy":
        case.registry["bot-code"] = SimpleNamespace(status="running")
    elif change == "approval":
        case.registry["bot-code"] = SimpleNamespace(status="connected", io=SimpleNamespace(approval={"id":"p"}))
    elif change == "question":
        task_records._save(case.root, task_questions.new_task(
            "When", "When?", ["Today", "Later"], who="bots/code", source=["pending"], from_="bot-code"))
    elif change == "external":
        write_json(state_path(case.root,"approvals.json"), {"a":dict(status="held", task=case.task)})
    elif change == "new_turn":
        case.messages.append(dict(role="user", content="Change the deadline"))
    elif change == "failed":
        case.record.status = "failed"
    elif change == "missing":
        case.messages.clear()
    else:
        bots.update_bot(case.root, "code", lambda bot: dict(bot, delivery_instance="other"))
    with pytest.raises(RemError):
        case.run("finish", revision)
    assert task_records.read(case.root,case.task)["status"] == "open"
    assert case.turns == ["bot-code"]


def test_same_bot_same_title_distinct_tasks(case):
    second = case.create("b")
    first = case.run()
    next_one = case.run(task=second)
    assert first["response"] == "Report a" and next_one["response"] == "Report b"
    with pytest.raises(RemError):
        case.run("finish", first["revision"], second)
    assert case.run("finish", first["revision"])["done"]
    assert case.run(task=second)["action"] == "finish"


def test_review_separates_followups_from_the_next_handoff(case):
    case.messages.extend([dict(role="user", content="Other subject"),
                          dict(role="assistant", content="Unrelated private chat"),
                          dict(role="user", content=f"REM followup {case.task} · bots/code\nReply: Tuesday"),
                          dict(role="assistant", content="Two checks passed.")])
    old = case.run()
    case.create("b")
    view = case.run()
    assert view["conversation"] == [{"role": "user", "text": "Tuesday"},
                                     {"role": "assistant", "text": "Two checks passed."}]
    assert view["response"] == "Report a"
    assert "Unrelated" not in str(view)
    assert work.display(case.messages[4]["content"]) == "Tuesday"
    with pytest.raises(RemError):
        case.run("finish",old["revision"])


def test_queued_reply_is_not_completed_work(case):
    previous = case.run()
    path = state_path(case.root, "tasks/do-example/receipt.json")
    write_json(path, {"result": "queued", "decision_task": case.task, "bot_session": "bot-code"})
    assert case.run()["blocked"] == "busy"
    with pytest.raises(RemError):
        case.run("finish", previous["revision"])


def test_review_requires_owner_and_does_not_publish(case, monkeypatch):
    import asyncio
    from connectonion.network.host.ws_router import rem

    changes = []
    monkeypatch.setattr("connectonion.rem.reader.owner_changed", lambda root: changes.append(root))
    routes = dict(rem_root=case.root, bot_storage=case.storage, bot_registry=case.registry,
                  trust_agent=SimpleNamespace(is_admin=lambda name: name in ("phone", "mac")))
    replies = []

    async def capture(frame):
        replies.append(frame)

    def invoke(name, **params):
        msg = dict(type="REM_WORK", request_id="r", task=case.task, **params)
        conn = dict(authenticated=True, signed_commands=True, agent_address=name)
        asyncio.run(rem.handle_rem_answer(msg, capture, conn, routes))
        return replies[-1]

    assert not invoke("guest", action="review")["ok"]
    review = invoke("mac", action="review")["result"]
    assert changes == []
    assert invoke("phone", action="finish", revision=review["revision"])["result"]["done"]
    assert invoke("mac", action="review")["result"]["action"] == "reopen"
    assert changes == [case.root]


@pytest.mark.parametrize("change", ["none", "recreated", "revoked", "changed", "busy"])
def test_followup_rechecks_at_receiver(case, change):
    view = case.run()
    msg = dict(action="followup", task=case.task, text="Please revise", revision=view["revision"])
    accepted = []

    def submit(sid, prompt, verify, acknowledge):
        if change == "recreated":
            bots.update_bot(case.root, "code", lambda bot: dict(bot, delivery_instance="replacement"))
        if change == "changed":
            case.messages.append(dict(role="assistant", content="New answer"))
        if change == "busy":
            case.registry[sid] = SimpleNamespace(status="running")
        if not verify("",lambda address: address == "phone" and change != "revoked"):
            return False
        accepted.append((sid, prompt))
        return True

    def send():
        return work.command(case.root, msg, work.InitialSender(submit), requester="phone",
                            storage=case.storage,registry=case.registry)

    if change == "none":
        assert send()["sent"]
        assert accepted == [("bot-code",f"REM followup {case.task} · bots/code\nReply: Please revise")]
        with pytest.raises(RemError):
            send()
        with pytest.raises(RemError):
            case.run("finish", view["revision"])
        assert len(accepted) == 1
    else:
        with pytest.raises(RemError):
            send()
        assert not accepted


def test_loopback_review_and_finish_require_cookie(case, monkeypatch):
    import json
    from tests.unit.test_rem_live_reader import call, live_host

    changes = []
    monkeypatch.setattr("connectonion.rem.reader.owner_changed", lambda root, **_: changes.append(root))
    identity = case.root / "qa-identity"
    identity.mkdir()
    routes = dict(rem_root=case.root, identity_dir=identity, bot_storage=case.storage,
                  bot_registry=case.registry)
    body = json.dumps(dict(action="review", task=case.task)).encode()
    assert call(routes, "POST", "/rem/bots", body=body)[0] == 401
    cookie = "co_rem=" + live_host.reader_token(identity)
    status, _, raw = call(routes, "POST", "/rem/bots", cookie=cookie, body=body)
    assert status == 200 and not changes
    finish = json.dumps(dict(action="finish", task=case.task, revision=json.loads(raw)["revision"])).encode()
    assert call(routes, "POST", "/rem/bots", body=finish)[0] == 401
    assert not work.rows(case.root)[0]["done"]
    status, _, raw = call(routes, "POST", "/rem/bots", cookie=cookie, body=finish)
    assert status == 200 and json.loads(raw)["done"] and changes == [case.root]
    assert case.turns == ["bot-code"]


def test_supervisor_reconciles_without_accepting_or_replaying(case):
    from connectonion.rem import work_supervisor
    def reconcile():
        work_supervisor.reconcile(case.root, case.storage, case.registry, "", "bot-code")
        return work.rows(case.root)[0]
    assert work.rows(case.root)[0]["stage"] == "accepted"
    case.record.status = "running"
    assert reconcile()["stage"] == "working"
    case.record.status = "done"
    row = reconcile()
    assert row["stage"] == "review" and not row["done"]
    assert row["display_title"] == "Report"
    before = task_records.read(case.root, case.task)["history"]
    assert reconcile() == row
    assert task_records.read(case.root, case.task)["history"] == before
    edit = dict(action="edit_task", task=case.task, revision=row["edit_revision"], title="Updated")
    assert work.command(case.root, edit)["display_title"] == "Updated"
    with pytest.raises(RemError):
        work.command(case.root, dict(edit, title="Stale"))
    assert reconcile()["display_title"] == "Updated"
    assert case.run()["response"] == "Report a"
    assert case.turns == ["bot-code"]


def test_intake_keeps_original_prompt_and_normalizes_long_request(case):
    text = "请帮我整理一下周报。然后核对这周的数字和上周的所有数据，最后把变动逐项列出。"
    req = dict(action="compose", key="f"*32, title=text, bot="bots/code")
    prompts = []
    def send(sid, prompt):
        prompts.append(prompt)
        return True
    result = work.command(case.root, req, send)
    assert result["display_title"] == "整理一下周报"
    assert text in prompts[0] and result["id"] in prompts[0]
    assert work.command(case.root, req, send)["id"] == result["id"]
    assert len(prompts) == 1


def test_display_edits_do_not_replay_pending_followup(case):
    from connectonion.rem import work_supervisor
    row = work.rows(case.root)[0]
    review = case.run()
    work_supervisor.reconcile(case.root, case.storage, case.registry, "")
    write_json(state_path(case.root, "task-followups/" + case.task + ".json"),
               {"revision": review["revision"]})
    work.command(case.root, dict(action="edit_task", task=case.task,
                                 title="Display only", revision=row["edit_revision"]))
    assert case.run() == {"blocked": "busy"}
    assert len(case.turns) == 1


def test_supervisor_does_not_move_other_tasks_when_bot_is_busy(case):
    from connectonion.rem import work_supervisor

    def sync():
        work_supervisor.reconcile(case.root, case.storage, case.registry, "")
        return {row["id"]: row["stage"] for row in work.rows(case.root)}

    assert sync()[case.task] == "review"
    second = case.create("b")
    case.messages.pop()
    case.record.status = "running"
    assert sync() == {case.task: "review", second: "working"}
    case.record.status = "failed"
    assert sync() == {case.task: "review", second: "interrupted"}
    case.record.status = "done"
    case.messages.append(dict(role="assistant", content="Second result"))
    assert sync() == {case.task: "review", second: "review"}
    assert case.turns == ["bot-code", "bot-code"]


def test_supervisor_does_not_transfer_another_tasks_question(case):
    from connectonion.rem import work_supervisor
    work_supervisor.reconcile(case.root, case.storage, case.registry, "")
    task_records._save(case.root, task_questions.new_task(
        "When", "When?", ["Today", "Later"], who="bots/code", source=["pending"], from_="bot-code"))
    work_supervisor.reconcile(case.root, case.storage, case.registry, "")
    assert work.rows(case.root)[0]["stage"] == "review"
    assert case.run()["blocked"] == "decision"


def test_supervisor_does_not_leave_failed_followup_in_review(case):
    from connectonion.rem import work_supervisor
    work_supervisor.reconcile(case.root, case.storage, case.registry, "")
    case.messages.append(dict(role="user", content=f"REM followup {case.task} · bots/code\nReply: More"))
    case.record.status = "interrupted"
    work_supervisor.reconcile(case.root, case.storage, case.registry, "")
    assert work.rows(case.root)[0]["stage"] == "interrupted"
    assert case.run().get("action") is None
    assert case.turns == ["bot-code"]


def test_provisional_titles_preserve_subject_and_expression(case):
    from connectonion.rem.work_supervisor import intake

    for expression in ("2**6", "2**8"):
        label = intake(f"请通过 REM 内部咨询向代码高手询问 Python 的 {expression} 是多少。然后告诉我结果。")
        assert label == f"Python 的 {expression} 是多少"
    assert intake("Check the contractor's reimbursement for installation") == "Check the contractor's…"


@pytest.mark.parametrize("edited", [True, False])
def test_supervisor_binds_label_once_and_owner_wins(case, edited):
    from connectonion.rem import work_supervisor
    row = work.rows(case.root)[0]
    other = case.create("b")
    original = task_records.read(case.root, case.task)
    case.messages[1]["rem_task_label"] = {"task": case.task, "title": "Summarize costs"}
    case.messages[3]["rem_task_label"] = {"task": case.task, "title": "Wrong task"}
    edit = dict(action="edit_task", task=case.task, revision=row["edit_revision"], title="My report")
    if edited:
        work.command(case.root, edit)
    reconcile = lambda: work_supervisor.reconcile(case.root, case.storage, case.registry, "")
    reconcile()
    rows = {r["id"]: r for r in work.rows(case.root)}
    assert rows[case.task]["display_title"] == ("My report" if edited else "Summarize costs")
    assert rows[other]["display_title"] == "Report"
    assert task_records.read(case.root, case.task)["title"] == original["title"]
    assert case.run()["response"] == "Report a"
    assert not reconcile()
    if not edited:
        assert work.command(case.root, edit)["display_title"] == "My report"
        assert not reconcile()
    assert len(case.turns) == 2


def test_native_title_is_bound_to_the_exact_request_and_hidden_from_chat(case, monkeypatch):
    import json
    from connectonion.cli.co_ai.native_host import host_agent_factory
    from connectonion.plugins import coding_agents
    from connectonion.rem import work_supervisor

    sid = "bot-code"
    prompt = case.messages[0]["content"]
    assert work_supervisor.title_task(case.root, sid, prompt) == case.task
    assert work_supervisor.title_task(case.root, sid, "Copied " + prompt) is None
    assert work_supervisor.title_task(case.root, "bot-research", prompt) is None
    received = []

    def provider(**kw):
        received.append(kw["prompt"])
        return json.dumps({"last_message": "Prepared\nREM_TITLE: Compare quarterly costs"})

    monkeypatch.setattr(coding_agents, "_run_codex", provider)
    factory = host_agent_factory(case.root, case.root, model="codex", rem_root=case.root)
    agent = factory(sid)
    assert agent.input(prompt) == "Prepared"
    assert len(received) == 1 and "REM_TITLE:" in received[0]
    message = agent.current_session["messages"][-1]
    assert message["content"] == "Prepared"
    assert message["rem_task_label"] == {"task": case.task, "title": "Compare quarterly costs"}
    case.messages[1] = message
    assert work_supervisor.reconcile(case.root, case.storage, case.registry, "")
    assert work.rows(case.root)[0]["display_title"] == "Compare quarterly costs"
    assert case.run()["response"] == "Prepared"
    from connectonion.rem import bot_files

    def broken_capture(*args):
        raise OSError("attachment unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(bot_files, "capture", broken_capture)
        reply = agent.input(prompt)
    assert "REM_TITLE" not in reply and "could not attach" in reply
    assert agent.input("Just chat") == "Prepared\nREM_TITLE: Compare quarterly costs"
    assert "rem_task_label" not in agent.current_session["messages"][-1]


@pytest.mark.parametrize("label", ["x"*29, "a@b.co", "https://example.com", "wait…", "bad\x00data"])
def test_unusable_label_does_not_replace_answer(label):
    from connectonion.rem.work_supervisor import split_label
    assert split_label("Report ready\nREM_TITLE: " + label, "task") == ("Report ready", None)


@pytest.mark.parametrize("label", ["计算 Python", "计算 Python 2**8", "咨询代码高手 Python 2**6"])
def test_suggestion_cannot_lose_the_requested_expression(label):
    from connectonion.rem.work_supervisor import relevant_label
    request = "请向代码高手询问 Python 的 2**6 是多少"
    assert not relevant_label(label, request)
    assert relevant_label("核对 Python 2**6", request)


def test_spoken_task_formatted_before_first_dispatch(case):
    text = "呃我现在就有一个问题，就是我觉得产品首页太乱了，然后请把待办整理一下，最后不要发布。"
    raw = "1. " + text + "\n2. 还有，保留原始记录。"
    request = dict(action="compose", key="e"*32, title=text[:40], notes=raw, bot="bots/code")
    calls = []
    def send(sid, prompt):
        calls.append((sid, prompt))
        return True
    row = work.command(case.root, request, send)
    assert len(row["display_title"]) <= 28 and not row["display_title"].startswith("呃")
    assert row["notes"].splitlines() == [
        "1. 产品首页太乱了", "2. 请把待办整理一下", "3. 不要发布。", "4. 保留原始记录。"]
    task = task_records.read(case.root, row["id"])
    assert dict(task["history"][0]["keys"])["notes"] == raw
    assert row["title"] == request["title"] and row["outlined"] is True
    assert calls == [("bot-code", work.handoff_prompt(task))]
    assert calls[0][1].startswith(row["display_title"]+"\n"+row["notes"])
    assert text[:40] not in calls[0][1]
    work.command(case.root, dict(action="edit_task", task=row["id"], title="整理首页",
                                 revision=row["edit_revision"]))
    updated = next(item for item in work.rows(case.root) if item["id"] == row["id"])
    assert updated["display_title"] == "整理首页"
    assert (updated["title"], updated["request_key"], updated["bot"]) == (
        request["title"], request["key"], request["bot"])
    assert work.command(case.root, request, send)["id"] == row["id"]
    assert len(calls) == 1


def test_prepared_voice_keeps_original_limits_and_never_reformats_on_submit(case, monkeypatch):
    from connectonion.rem import task_outline, work_supervisor
    raw = "我想重新梳理一下首页的资料流和事项列表，" * 6 + "先做原型，不要发布。"
    calls = []
    def suggest(text, **kw):
        calls.append(text)
        return {"title":"梳理首页信息架构", "points":["统一资料流和事项列表。", "先做原型，不要发布。"]}
    monkeypatch.setattr(task_outline, "_suggest", suggest)
    formatted = task_outline.outline(raw, root=case.root)
    req = dict(action="compose", key="c"*32, title=formatted["outlineTitle"],
               notes=formatted["outlineNotes"], bot="bots/code")
    sent = []
    def send(sid, text):
        sent.append(text)
        return True
    row = work.command(case.root, req, send)
    assert row["display_title"] == "梳理首页信息架构"
    assert row["notes"] == "1. 统一资料流和事项列表。\n2. 先做原型，不要发布。"
    assert row["notes"] in sent[0]
    assert raw in work_supervisor.source_request(case.root, row["id"])
    assert work.command(case.root, req, send)["id"] == row["id"]
    assert len(sent) == len(calls) == 1


def test_no_external_formatter_for_manually_numbered_notes(case, monkeypatch):
    from connectonion.rem import task_outline
    monkeypatch.setattr(task_outline, "_suggest", lambda *a, **kw: pytest.fail("unexpected inference"))
    req = dict(action="compose", key="e"*32, title="仅检查", notes="1. " + "核对每一条记录" * 20, bot="bots/code")
    work.command(case.root, req, lambda *args: True)


@pytest.mark.parametrize("status", ["answered", "failed", "busy", "unknown", "accepted",
                                   "unavailable", "foreign", "missing", "mismatch"])
def test_specialist_receipt_on_same_task(case, status):
    from connectonion.rem import work_supervisor
    case.record.session["owner"] = "fern"
    sent = "answered" if status in ("foreign", "missing", "mismatch") else status
    case.messages[-1]["rem_receipt"] = dict(id="a"*32, to="product", status=sent)
    if status not in ("missing", "accepted", "unknown"):
        case.storage["bot-product"] = SimpleNamespace(session={
            "owner": "other" if status == "foreign" else "fern",
            "messages": [dict(role="user", rem_consultation={
                "from": "bot-code", "id": ("b" if status == "mismatch" else "a")*32}),
                dict(role="assistant", content="Advice")]})
    reconcile = lambda: work_supervisor.reconcile(case.root, case.storage, case.registry, "")
    assert reconcile()
    row = work.rows(case.root)[0]
    assert row["consulted_bot"] == "bots/product"
    assert row["consultation_status"] == ("unverified" if status != sent else sent)
    if status in ("accepted", "unknown"):
        assert row["stage"] == "working" and case.run()["blocked"] == "busy"
        case.storage["bot-product"] = SimpleNamespace(session={"owner":"fern","messages":[
            dict(role="user", rem_consultation={"from":"bot-code","id":"a"*32}),
            dict(role="assistant", content="Late advice")]})
        assert reconcile()
        assert case.run()["specialist_reply"] == "Late advice"
        assert work.rows(case.root)[0]["stage"] == "review"
    elif status == "answered":
        assert row["stage"] == "review" and case.run()["action"] == "finish"
        assert case.run()["specialist_reply"] == "Advice"
    else:
        assert row["stage"] == "interrupted"
        failed = case.run()
        assert failed["blocked"] == "interrupted" and failed["can_reply"]
        with pytest.raises(RemError):
            case.run("finish", failed["revision"])
    assert not reconcile()
    assert case.turns == ["bot-code"]


def test_owner_recovers_from_refused_specialist(case):
    from connectonion.rem import work_supervisor

    case.messages[-1]["rem_receipt"] = dict(id="a"*32, to="product", status="busy")
    assert work_supervisor.reconcile(case.root, case.storage, case.registry, "")
    view = case.run()

    def send(sid, prompt, verify, acknowledge):
        assert verify("", lambda address: address == "phone")
        case.messages.extend([dict(role="user", content=prompt), dict(role="assistant", content="Revised")])
        return True

    result = work.command(case.root, dict(action="followup", task=case.task, revision=view["revision"],
                                          text="Handle this yourself"), work.InitialSender(send),
                          requester="phone", storage=case.storage, registry=case.registry)
    assert result["sent"]
    assert work_supervisor.reconcile(case.root, case.storage, case.registry, "")
    row = work.rows(case.root)[0]
    assert row["stage"] == "review" and "consultation_status" not in row
    assert case.run()["conversation"][-1]["text"] == "Revised"


def test_personal_detail_edit_survives_reload_and_create_retry(case):
    from connectonion.rem.files import Notebook
    Notebook(case.root).write("people/ada.md", "# Ada\n")
    req = dict(action="create", title="Original", key="d"*32, notes="before")
    row = work.command(case.root, req)
    assert row["editable_details"] is True
    original = task_records.read(case.root, row["id"])["history"][0]
    edit = dict(action="edit_task", task=row["id"], revision=row["edit_revision"], title="Call Ada",
                planned="2027-01-03T08:30", notes="Ask about the report\nReview totals", refs='["people/ada.md"]')
    updated = work.command(case.root, edit)
    assert updated["display_title"] == "Call Ada"
    assert updated["notes"] == edit["notes"] and updated["planned"] == edit["planned"]
    assert updated["refs"] == ["people/ada.md"]
    assert task_records.read(case.root, row["id"])["about"] == updated["refs"]
    assert work.command(case.root, req) == updated
    with pytest.raises(RemError):
        work.command(case.root, edit)
    version = updated["edit_revision"]
    for bad in ({"refs": '["people/missing.md"]'}, {"planned": "2027-02-30T15:00"}, {"bot": "bots/code"}):
        with pytest.raises(RemError):
            work.command(case.root, dict(edit, revision=version, title="Not saved", **bad))
    assert work.command(case.root, dict(edit, revision=version)) == updated
    cleared = work.command(case.root, dict(edit, revision=version, notes="", planned="", refs="[]"))
    assert not any(cleared.get(key) for key in ("refs", "planned", "notes"))
    assert cleared["edit_revision"] != version
    assert work.command(case.root, req) == cleared
    assert task_records.read(case.root, row["id"])["history"][0] == original


def test_personal_detail_edit_never_rewrites_dispatched_work(case):
    row = next(row for row in work.rows(case.root) if row["id"] == case.task)
    assert not row.get("editable_details")
    with pytest.raises(RemError):
        work.command(case.root, dict(action="edit_task", task=case.task, revision=row["edit_revision"],
                                     title="Other", notes="Do this instead"))
    assert next(item for item in work.rows(case.root) if item["id"] == case.task) == row


def test_owner_replacing_memory_links_preserves_project_assignment():
    history = [
        dict(verb="create", who="owner", keys=[
            ("title", "Review"), ("status", "in_progress"), ("about", "people/old.md"),
            ("project", "projects/demo.md"), ("due", "2026-12-30"), ("owner", "owner"),
        ]),
        dict(verb="context", who="owner", keys=[("replace_refs", "1"), ("about", "people/new.md")]),
        dict(verb="context", who="bot", keys=[("replace_refs", "1"), ("about", "people/other.md")]),
    ]
    summary = task_records._summary(history)
    assert summary["about"] == ["people/new.md"]
    assert summary["status"] == "in_progress"
    assert summary["project"] == "projects/demo.md"
    assert summary["due"] == "2026-12-30"
    assert summary["owner"] == "owner"
