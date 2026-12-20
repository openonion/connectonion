"""Host routes only explicit decisions, never question marks, back to a handoff."""

import json
import re

import pytest

from connectonion.rem import bots, task_db, task_questions as questions, task_records as tasks, work
from connectonion.rem.config import prepare
from connectonion.rem.files import RemError


@pytest.fixture(params=["markdown", "sqlite"])
def root(request, tmp_path):
    root = tmp_path / "rem"
    prepare(root)
    if request.param == "sqlite":
        task_db.migrate(root, write=True)
    bots.provision(root)
    return root


def create(root, key="a"):
    messages = []
    row = work.command(
        root,
        dict(action="compose", key=key * 32, title="Plan", bot="bots/code"),
        lambda sid, prompt: messages.append(prompt) or True,
    )
    return row["id"], messages[0]


def choice(root, card, send):
    return questions.answer_choice(
        root,
        dict(task=card["task"], revision=card["revision"], option="Tuesday"),
        bot_turn=send,
        ensure_owner=lambda _: True,
    )


def test_native_choice_routes_once_to_original_task(root, monkeypatch):
    from connectonion.cli.co_ai.native_host import host_agent_factory
    from connectonion.network.host.session import SessionStorage
    from connectonion.network.host.session.turn import input_handler
    from connectonion.plugins import coding_agents

    task_id, prompt = create(root)
    calls = []

    def run(**kwargs):
        calls.append(kwargs)
        marker = re.search(r"REM_ASK_[a-f0-9]{24}", kwargs["prompt"])
        reply = (
            "Ready on Tuesday"
            if len(calls) > 1
            else (marker[0] + ' {"question":"When?","options":["Monday","Tuesday"]}' if marker else "When?")
        )
        return json.dumps(dict(session_id="test", last_message=reply, exit_code=0))

    monkeypatch.setattr(coding_agents, "_run_codex", run)

    def turn(text):
        factory = host_agent_factory(root.parent, root.parent, model="codex")
        storage = SessionStorage(root.parent / "session.jsonl")
        storage.bot_root = root
        input_handler(
            factory,
            storage,
            text,
            3600,
            {"session_id": "bot-code"},
            requester={"address": "owner", "level": "admin"},
            is_admin=True,
        )
        return bots.session_view(storage.get("bot-code"))["messages"]

    assert turn(prompt)[-1]["text"] == "When?"
    (card,) = questions.bot_choices(root)
    assert card["task"] == task_id
    submitted = []
    send = lambda sid, text: submitted.append((sid, text)) or True
    choice(root, card, send)
    with pytest.raises(RemError):
        choice(root, card, send)
    ((sid, reply),) = submitted
    assert sid == "bot-code" and work.display(reply) == "Tuesday"
    messages = turn(reply)
    assert messages[-1]["text"] == "Ready on Tuesday"
    assert messages[-2]["reply_to"] == card["id"]
    assert not questions.pending(root)
    assert [e["verb"] for e in tasks.read(root, task_id)["history"]] == ["create", "hand", "ask", "answer"]
    assert not work.rows(root)[0]["done"]


def test_other_task_and_prose_are_not_decisions(root):
    from connectonion.rem import delegated_decision as dd

    first, prompt = create(root)
    second, other = create(root, "b")
    assert not dd.bind(root, "bot-other", prompt)
    assert not dd.bind(root, "bot-code", "Any updates?")
    binding = dd.bind(root, "bot-code", other)
    text = ' {"question":"When?","options":["Monday","Tuesday"]}'
    for output in ["When?", "REM_ASK_wrong" + text, "Example: " + binding.marker + text]:
        assert binding.consume(output) == output
    assert not questions.pending(root)
    assert binding.consume(binding.marker + text) == "When?"
    binding.consume(binding.marker + text)
    assert [q["task"] for q in questions.pending(root)] == [second]
    assert not tasks.read(root, first)["asking"]


@pytest.mark.parametrize("change", ["recreated", "closed", "other_ask", "extra_field", "duplicate", "bad_json"])
def test_stale_or_unsafe_choice(root, change):
    from connectonion.rem import delegated_decision as dd

    task_id, prompt = create(root)
    binding = dd.bind(root, "bot-code", prompt)
    payload = dict(question="When?", options=["Monday", "Tuesday"])
    if change == "recreated":
        bots.update_bot(root, "code", lambda bot: dict(bot, delivery_instance="other"))
    elif change == "closed":
        tasks.append(root, task_id, "owner", "done")
    elif change == "other_ask":
        tasks.ask(root, task_id, "bots/code", "Other?", from_="bot-code", options=["A", "B"])
    elif change == "extra_field":
        payload["request"] = "approve"
    elif change == "duplicate":
        payload["options"] = ["A", "A"]
    result = binding.consume(binding.marker + " " + ("{" if change == "bad_json" else json.dumps(payload)))
    assert "REM_ASK_" not in result
    assert not any(q["question"] == "When?" for q in questions.pending(root))


def ask(binding):
    return binding.consume(binding.marker + ' {"question":"When?","options":["Monday","Tuesday"]}')


@pytest.mark.parametrize("accepted", [True, None])
def test_turn_starts_before_host_ack(root, accepted):
    from connectonion.rem import delegated_decision as dd

    turns = []

    def send(session, prompt):
        turns.append(dd.bind(root, session, prompt))
        return accepted

    work.command(root, dict(action="compose", key="a" * 32, title="Plan", bot="bots/code"), send)
    assert turns[0]
    ask(turns[0])
    assert bool(questions.pending(root)) == bool(accepted)


@pytest.mark.parametrize("when", ["before", "queued", "lost", "next"])
def test_continue_only_original_assignment(root, when):
    from connectonion.rem import delegated_decision as dd, tasks as runs

    task_id, prompt = create(root)
    ask(dd.bind(root, "bot-code", prompt))
    (card,) = questions.bot_choices(root)
    sent = []

    def replace():
        bots.update_bot(root, "code", lambda bot: dict(bot, delivery_instance="other"))

    def send(sid, reply):
        sent.append(reply)
        if when == "lost":
            raise OSError("ack lost")
        return True

    if when == "before":
        replace()
        with pytest.raises(RemError):
            choice(root, card, send)
        assert not sent and questions.pending(root)
    elif when == "queued":
        choice(root, card, lambda *args: False)
        replace()
        runs.retry_bot_queue(root, send)
        assert not sent
    elif when == "lost":
        with pytest.raises(OSError):
            choice(root, card, send)
        runs.retry_bot_queue(root, send)
        assert len(sent) == 1
    else:
        choice(root, card, send)
        ask(dd.bind(root, "bot-code", sent[0]))
        (other,) = questions.bot_choices(root)
        assert other["task"] == task_id and other["revision"] != card["revision"]


@pytest.mark.parametrize("accepted", [True, False, None])
def test_question_finished_before_ack(root, accepted):
    from connectonion.rem import delegated_decision as dd

    def send(session, prompt):
        ask(dd.bind(root, session, prompt))
        assert not questions.pending(root)
        return accepted

    work.command(root, dict(action="compose", key="a"*32, title="Plan", bot="bots/code"), send)
    assert len(questions.pending(root)) == int(bool(accepted))


def test_review_recovers_only_exact_completed_answer_without_replay(root):
    from types import SimpleNamespace
    from connectonion.rem import delegated_decision as dd, tasks as runs

    task_id, prompt = create(root)
    ask(dd.bind(root, "bot-code", prompt))
    card, = questions.bot_choices(root)
    sent = []
    choice(root, card, lambda sid, text: sent.append(text))
    messages = [dict(role="user", content=prompt), dict(role="assistant", content="When?")]
    storage = {"bot-code": SimpleNamespace(status="done", session={"messages": messages})}

    def review(action="review", revision=None):
        return work.command(root, dict(action=action, task=task_id, revision=revision),
                            storage=storage, registry={})

    assert review().get("blocked")
    messages.extend([dict(role="user", content=sent[0].replace("Tuesday", "Monday")),
                     dict(role="assistant", content="Finished")])
    assert review().get("blocked")
    messages[-2]["content"] = sent[0]
    result = review()
    assert review("finish", result["revision"])["done"]
    runs.retry_bot_queue(root, lambda *args: pytest.fail("replayed"))


def test_refused_attempt_cannot_publish_late_after_retry(root):
    from connectonion.rem import delegated_decision as dd
    turns = []

    def refuse(session, prompt):
        turns.append(dd.bind(root, session, prompt))
        return False

    work.command(root, dict(action="compose", key="a"*32, title="Plan", bot="bots/code"), refuse)
    work.retry_initial(root, lambda *args: True)
    assert work.rows(root)[0]["sent"]
    ask(turns[0])
    assert not questions.pending(root)
