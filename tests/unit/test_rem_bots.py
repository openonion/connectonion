"""Bots (#3707, #3601, #3636): role packs, the cards made from them, and where each Bot's work stands."""

import pytest

from connectonion.rem import bots, task_records
from connectonion.rem.files import Notebook, RemError

DEFAULTS = ["context_manager", "correspondence", "research", "product", "code"]


@pytest.fixture
def root(tmp_path):
    path = tmp_path / "rem"
    path.mkdir()
    return path


def test_seven_packs_ship_five_of_them_defaults_with_the_chief_of_staff_first():
    packs = bots.packs()
    assert [pack["role"] for pack in packs] == DEFAULTS + ["marketing", "creator_ops"]
    assert [pack["name"] for pack in packs[:5]] == ["工作总管", "往来管家", "深度研究员", "产品大师", "代码高手"]
    assert [pack["default"] for pack in packs] == [True] * 5 + [False] * 2
    for pack in packs:
        assert pack["title"] and pack["icon"] and pack["version"] == 1 and "## First useful result" in pack["body"]


def test_provision_creates_the_defaults_once_and_never_rewrites_a_card(root):
    first = bots.provision(root)
    assert first == {"created": [f"bots/{bots.slug(role)}.md" for role in DEFAULTS], "kept": []}
    notebook = Notebook(root)
    renamed = notebook.read("bots/correspondence.md").replace("# 往来管家", "# 我的邮件助手")
    notebook.write("bots/correspondence.md", renamed)
    again = bots.provision(root)
    assert again["created"] == [] and len(again["kept"]) == 5
    assert notebook.read("bots/correspondence.md") == renamed


def test_an_optional_pack_comes_only_when_asked_and_an_unknown_one_is_refused(root):
    assert bots.provision(root, ["creator_ops"], defaults=False) == {"created": ["bots/creator-ops.md"], "kept": []}
    with pytest.raises(RemError, match="No role pack 'designer'"):
        bots.provision(root, ["designer"])


def test_a_card_is_a_header_for_code_and_a_body_for_the_bot(root):
    bots.provision(root, ["correspondence"], defaults=False)
    fields, body = bots.parse_card(Notebook(root).read("bots/correspondence.md"))
    assert fields["role"] == "correspondence" and fields["pack"] == 1 and fields["status"] == "active"
    assert fields["automations"] == [{"name": "Draft replies to what waits on you", "when": "Each night", "on": False}]
    assert body.startswith("# 往来管家 · Executive Assistant") and "## Notes" in body and "role:" not in body
    assert bots.parse_card("# Just a page\n") == ({}, "# Just a page\n")


def test_the_night_creates_the_defaults_once_and_a_deleted_bot_stays_deleted(root):
    assert len(bots.first_pass(root)["created"]) == 5
    Notebook(root).delete("bots/code.md")
    assert bots.first_pass(root) is None
    assert not (root / "bots/code.md").exists()


def test_the_night_leaves_a_notebook_that_already_has_a_bot_alone(root):
    bots.provision(root, ["research"], defaults=False)
    assert bots.first_pass(root) is None
    assert [row["record"] for row in bots.listing(root)] == ["bots/research.md"]


def test_each_bots_work_reads_needs_you_in_progress_planned_and_done(root):
    def handed(title):
        task = task_records.create(root, title, at="2026-12-01T09:00:00Z")["id"]
        task_records.append(root, task, "owner", "hand", bot="bots/code", at="2026-12-01T09:01:00Z")
        return task
    asking, working, planned, finished = (handed(title) for title in ("Asks", "Works", "Waits", "Finished"))
    task_records.ask(root, asking, "bots/code", "Which branch?", at="2026-12-01T09:02:00Z")
    task_records.append(root, working, "bots/code", "context", at="2026-12-01T09:03:00Z", name="c1")
    task_records.append(root, finished, "bots/code", "done", at="2026-12-01T09:04:00Z")
    task_records.create(root, "Nobody's", at="2026-12-01T09:05:00Z")
    states = {row["title"]: row["state"] for row in bots.bot_work(root)["bots/code.md"]}
    assert states == {"Asks": "needs_you", "Works": "in_progress", "Waits": "planned", "Finished": "done"}


def test_the_reader_shows_a_card_header_as_fields_and_its_body_as_the_page(root):
    from connectonion.rem import store
    from connectonion.rem.reader import snapshot
    bots.provision(root, ["code"], defaults=False)
    row = next(r for r in snapshot(root, local=True)["records"] if r["path"] == "bots/code.md")
    assert row["bot"]["role"] == "code" and row["title"] == "代码高手 · The Maintainer" and "role:" not in row["text"]
    store.refresh(root)
    page = store.get_record(root, "bots/code.md")
    assert page["bot"]["role"] == "code" and "role:" not in page["text"]


def test_the_command_lists_packs_creates_the_defaults_and_names_the_next_step(root):
    from typer.testing import CliRunner
    from connectonion.cli.main import app
    run = lambda *args: CliRunner().invoke(app, ["rem", "--root", str(root), "bots", *args])  # noqa: E731
    empty = run()
    assert empty.exit_code == 0 and "No Bots yet" in empty.output and "co rem bots provision" in empty.output
    assert "creator_ops  自媒体主编 · Managing Editor  optional" in run("packs").output
    made = run("provision")
    assert made.exit_code == 0 and "Created: bots/context-manager.md" in made.output and "bots list" in made.output
    assert "Created: none" in run("provision").output
    listed = run("list").output.splitlines()
    assert listed[0].startswith("bots/context-manager.md  工作总管") and len([line for line in listed if line.startswith("bots/")]) == 5
    assert run("provision", "--role", "nobody").exit_code != 0


def test_handoff_roles_and_runtime_follow_active_cards(root):
    assert bots.recommend({"kind": "reply"}, []) is None
    bots.provision(root)
    cards = bots.active(root)
    for row, slug in [({"kind": "reply"}, "correspondence"), ({"repo": "fern"}, "code"),
                      ({"tags": ["research"]}, "research"), ({"text": "design decision"}, "product"),
                      ({}, "context-manager")]:
        assert bots.recommend(row, cards) == "bots/" + slug
    book = Notebook(root)
    path = "bots/code.md"
    card = book.read(path)
    book.write(path, card.replace("harness: codex", "harness: claude"))
    assert bots.runtime(root, "bots/code") == "claude"
    book.write(path, card.replace("harness: codex\n", ""))
    assert bots.runtime(root, "bots/code") == "codex"
    book.write(path, card.replace("status: active", "status: paused"))
    assert bots.recommend({"repo": "fern"}, bots.active(root)) == "bots/context-manager"
    with pytest.raises(RemError, match="active Bot"):
        bots.runtime(root, "bots/code")
    book.delete("bots/context-manager.md")
    assert bots.recommend({"repo": "fern"}, bots.active(root)) == "bots/correspondence"


def test_conversation_shares_the_tasks_question_and_answer(root):
    from connectonion.rem import task_questions
    bots.provision(root)
    bot = "bots/correspondence"
    task = task_records.create(root, "Reply to Fern", at="2026-12-01T09:00:00Z")["id"]
    task_records.append(root, task, "owner", "hand", bot=bot, at="2026-12-01T09:01:00Z")
    task_records.ask(root, task, bot, "When?", options=["Tuesday"], at="2026-12-01T09:02:00Z")
    card, = task_questions.pending(root)
    messages = bots.conversations(root)[bot]
    assert [(m["kind"], m["text"]) for m in messages] == [("hand", "Reply to Fern"), ("ask", "When?")]
    assert messages[0]["task"] == task
    task_questions.answer(root, task, card["revision"], "Tuesday")
    assert not task_questions.pending(root)
    answer, failure = bots.conversations(root)[bot][-2:]
    assert answer["text"] == "Tuesday" and failure["retry"]
    with pytest.raises(RemError):
        task_questions.answer(root, task, card["revision"], "Tuesday")


def test_answer_continues_the_asking_receipt_in_its_own_runtime_and_folder(root, monkeypatch):
    from connectonion.rem import tasks, task_questions
    from connectonion.rem.files import write_json
    bot = "bots/correspondence"
    work = {"key": "people/fern.md\nReply", "keys": ["people/fern.md\nReply"], "title": "Reply",
            "record": "people/fern.md", "text": "Reply"}
    saved = tasks.reserve(root, work, bot=bot, agent="claude")
    saved.update(result="completed", session_id="fern-session", cwd=str(root), finished_at=saved["queued_at"])
    write_json(tasks.directory(root, saved["id"]) / "receipt.json", saved)
    task_records.record_hand(root, saved)
    task, = task_records.listing(root)
    task_records.ask(root, task["id"], bot, "Pick a day", from_="fern-session", options=["Monday"])
    card, = task_questions.pending(root)
    runs = []
    monkeypatch.setattr(tasks, "start", lambda root, id: runs.append(tasks.status(root, id)))
    task_questions.answer(root, task["id"], card["revision"], "Monday")
    run, = runs
    assert (run["resume_session"], run["resume_cwd"], run["agent"]) == ("fern-session", str(root), "claude")
    assert "Monday" in run["prompt"] and task_records.read(root, task["id"])["status"] == "open"


def test_chat_orders_receipt_steps_log_and_result_and_keeps_shared_projection_private(root, monkeypatch):
    from connectonion.rem import reader, tasks
    from connectonion.rem.files import write_json
    bots.provision(root)
    bot = "bots/code"
    monkeypatch.setattr(tasks, "start", lambda root, id, agent=None: tasks.status(root, id))
    receipt = bots.send_message(root, bot, "Inspect the fern project")
    folder = tasks.directory(root, receipt["id"])
    receipt.update(started_at="2099-01-01T01:00:00Z", result="completed", finished_at="2099-01-01T02:00:00Z")
    write_json(folder / "receipt.json", receipt)
    (folder / "events.jsonl").write_text('{"at":"2099-01-01T01:01:00Z","summary":"Reading files"}\n')
    (folder / "result.md").write_text("# Reviewed the fern project\nReviewed the report.")
    messages = reader.snapshot(root, local=True)["bot_chats"][bot]
    assert [m["kind"] for m in messages] == ["message", "started", "step", "completed"]
    assert {m["receipt"] for m in messages} == {receipt["id"]}
    assert messages[2]["text"] == "Reading files" and messages[-1]["text"] == "Reviewed the fern project"
    shared = reader.snapshot(root)["bot_chats"][bot]
    assert [m["text"] for m in shared] == [m["text"] for m in messages]
    assert all(set(m) == {"kind", "at", "text"} for m in shared)


@pytest.mark.parametrize('text,role', [('你答应 Michael 加看门狗、禁休眠并更新 HANDOFF.md','code'),
                                      ('你答应 BREAD 合并 #2511 并纳入下一版本','code'),
                                      ('Jiexuan 想让你审阅源码草稿并给出方向','code'),
                                      ('Gabriella 想让你告知首选地点及地址用途','correspondence')])
def test_owner_examples_and_preferred_role(root, text, role):
    bots.provision(root)
    cards = bots.active(root)
    assert bots.recommend({'text': text}, cards) == 'bots/' + role
    assert bots.recommend({'text': text, 'role': 'product'}, cards) == 'bots/product'


def test_composer_failed_handoff_does_not_claim_sent(root, monkeypatch):
    from connectonion.rem import tasks
    bots.provision(root)
    def busy(*args):
        raise RemError('busy')
    monkeypatch.setattr(tasks, 'start_handoff', busy)
    with pytest.raises(RemError, match='busy'):
        bots.send_message(root, 'bots/code', 'Hello')
    assert not bots.conversations(root).get('bots/code')


def test_choose_another_bot_while_queued(root):
    from connectonion.rem import tasks
    work = dict(key='item', keys=['item'], text='hello', title='hello')
    first = tasks.reserve(root, work, bot='bots/code')
    second = tasks.reserve(root, work, bot='bots/product', agent='claude')
    assert (first['id'], 'bots/product', 'claude') == (second['id'], second['bot'], second['agent'])


@pytest.mark.parametrize("public", [False, True])
def test_recent_bot_turns_and_card_in_shell(root, public):
    from connectonion.rem.reader import snapshot
    bots.provision(root, ["code"], defaults=False)
    import json
    from connectonion.rem.files import state_path
    log = state_path(root, "bots/code/messages.jsonl")
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("".join(json.dumps({"kind": "message", "at": f"2026-12-01T09:{i:02}:00Z",
                                      "text": f"Visible {i}\nSecret {i} [private]"}) + "\n" for i in range(25)))
    shell = snapshot(root, local=True, today=True, public_only=public)
    card = next(r for r in shell["records"] if r["path"] == "bots/code.md")
    assert card["bot"]["icon"]
    assert "Investigates, reviews, patches and tests" in card["text"]
    messages = shell["bot_chats"]["bots/code"]
    assert 0 < len(messages) < 25
    assert "Visible 24" in messages[-1]["text"]
    if public:
        assert "Secret" not in str(messages)


def test_public_bot_suggestion_has_no_private_title_or_action_key(root):
    from connectonion.rem.reader import snapshot
    bots.provision(root, ["code"], defaults=False)
    Notebook(root).write("people/otis.md", "# Otis\n\n## Open threads\n"
                         "- You owe Otis a review of the brine-canary memo [private].\n")
    shell = snapshot(root, today=True, public_only=True)
    assert shell["bot_suggestions"]["bots/code"] == ["1 passage hidden"]
    assert "brine-canary" not in str(shell)


def test_shared_result_summary_preserves_privacy_past_the_preview_boundary(root, monkeypatch):
    from connectonion.rem import reader, tasks
    from connectonion.rem.files import write_json
    bots.provision(root, ["code"], defaults=False)
    monkeypatch.setattr(tasks, "start", lambda root, id, agent=None: tasks.status(root, id))
    receipt = bots.send_message(root, "bots/code", "Run the checks")
    folder = tasks.directory(root, receipt["id"])
    receipt.update(result="completed", finished_at="2099-01-01T02:00:00Z")
    write_json(folder / "receipt.json", receipt)
    (folder / "result.md").write_text("Canary " + "x" * 250 + " [sensitive]\nAppendix")
    shell = reader.snapshot(root, today=True, public_only=True)
    assert shell["bot_chats"]["bots/code"][-1]["text"] == "1 passage hidden"
