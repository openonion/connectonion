"""Nightly delivery uses synthetic Hosts and a real Task answer and SQLite ledger."""

import pytest
from connectonion import address
from connectonion.rem import briefings as br, task_db, task_questions
from connectonion.rem.files import Notebook, maintenance_lock
from connectonion.network.trust import nodes


@pytest.fixture
def books(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    ka, kb = address.generate(), address.generate()
    for root, peer in [(a, kb), (b, ka)]:
        root.mkdir()
        task_db.migrate(root, write=True)
        folder = root / "agents"
        folder.mkdir()
        (folder / "team.policy.md").write_text(
            '---\nkind: agent\ntrust: {level: contact}\nidentities:\n  - {id: "'
            + peer["address"]
            + '", verified: owner}\n---\n'
        )
    Notebook(a).write(
        "projects/launch.md",
        "# Launch\n\n## Facts\n- Tags: product\n- [public] Release approved [1]\n\n## Sources\n[1] private original",
    )
    nodes.set_public(a, "projects/launch", "auto")
    br.propose(a, ka, kb["address"], ["product"])
    return a, b, ka, kb


def approve(root, answer="Enable nightly"):
    (card,) = task_questions.pending(root)
    task_questions.answer(root, card["task"], card["revision"], answer)


def test_night_and_replay(books, tmp_path):
    a, b, ka, kb = books
    results = []

    def send(peer, path):
        assert peer == kb["address"]
        assert b"approved" not in path.read_bytes()
        results.append(br.receive(b, kb, ka["address"], path, local_file=True))
        assert br.receive(b, kb, ka["address"], path, local_file=True) == 0
        return True

    with maintenance_lock(a):
        assert br.run(a, ka, send)["waiting"] == 1
    assert not results
    approve(a)
    with maintenance_lock(a):
        assert br.run(a, ka, send)["sent"] == 1
        assert br.run(a, ka, send)["sent"] == 0
        page = Notebook(a)
        page.write(
            "projects/launch.md",
            page.read("projects/launch.md").replace("approved [1]", "**approved** [1]\n- [public] Deadline Friday [1]"),
        )
        assert br.run(a, ka, send)["sent"] == 1
    assert results == [1, 1]
    assert [x["text"] for x in br.inbox(b)] == ["Release approved", "Deadline Friday"]


def test_uncertain_delivery_and_revocation(books):
    a, b, ka, kb = books
    approve(a)
    with maintenance_lock(a):
        assert br.run(a, ka, lambda *args: False)["failed"] == 1
        assert br.run(a, ka, lambda *args: True)["sent"] == 1
    br.stop(a, kb["address"])
    assert not br.status(a)[0]["enabled"]


def test_decline_is_sticky(books):
    a, b, ka, kb = books
    approve(a, "Do not send")
    with maintenance_lock(a):
        assert br.run(a, ka, lambda *args: pytest.fail("declined"))["sent"] == 0
    br.propose(a, ka, kb["address"], ["product"])
    assert not task_questions.pending(a)


@pytest.mark.parametrize(
    "unsafe",
    [
        "[sensitive] private",
        "NDA with client",
        "salary $500",
        "personal health",
        "They said “private”",
        "perhaps tomorrow",
        "gmail:123",
        "secret token",
        "third party [personal]",
    ],
)
def test_policy_holds(books, unsafe):
    a, b, ka, kb = books
    approve(a)
    Notebook(a).write("projects/launch.md", f"# Launch\n\n## Facts\n- Tags: product\n- [public] {unsafe} [1]\n")
    with maintenance_lock(a):
        assert br.run(a, ka, lambda *args: pytest.fail("sent"))["sent"] == 0


def test_real_inbox_and_scheduled_round(books, tmp_path, monkeypatch):
    import json, hashlib, shutil
    from connectonion.network.host.file_inbox import files_dir
    from connectonion.rem import capture
    from importlib import import_module

    a, b, ka, kb = books
    approve(a)
    br.follow(b, kb, ka["address"], True)
    directory = tmp_path / ".co"
    monkeypatch.setattr("connectonion.project.project_co_dir", lambda: directory)

    monkeypatch.setattr(br.wire, "project_co_dir", lambda: directory)

    def store(keys, peer, path):
        folder = files_dir(directory)
        folder.mkdir(parents=True)
        shutil.copy(path, folder / path.name)
        (folder / "received.jsonl").write_text(
            json.dumps(
                {
                    "from": keys["address"],
                    "name": path.name,
                    "path": path.name,
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    "size": path.stat().st_size,
                }
            )
        )
        return True

    monkeypatch.setattr(br, "_send", store)
    monkeypatch.setattr(import_module("connectonion.network.connect"), "_this_callers_identity", lambda: ka)
    with maintenance_lock(a):
        assert br.scheduled(a)["sent"] == 1
        assert br.scheduled(a) == {}
        from datetime import date
        monkeypatch.setattr("connectonion.rem.service.notebook_today", lambda root: date(2099, 1, 1))
        assert br.scheduled(a)["sent"] == 0
    with maintenance_lock(b):
        assert br.exchange(b, kb)["received"] == 1
        monkeypatch.setattr(br, "receive", lambda *args: pytest.fail("read the same file again"))
        assert br.exchange(b, kb)["received"] == 0
    (item,) = capture.pending(b, [], 10, 10000)
    assert item["role"] == "other" and item["text"] == "Release approved"
    from connectonion.rem.files import state_path
    next(state_path(b, "capture-queue").glob("*.json")).unlink()
    with maintenance_lock(b):
        assert br.exchange(b, kb)["received"] == 0
    assert capture.pending(b, [], 10, 10000) == []


def test_history_import_cannot_authorize(books):
    from connectonion.rem.task_events import put

    a, b, ka, kb = books
    (card,) = task_questions.pending(a)
    for verb, data in [("answer", {"q": "q1", "value": "Enable nightly"}), ("done", {})]:
        put(a, {"task": card["task"], "verb": verb, "who": "owner", "data": data, "at": "2099-01-01T01:00:00Z"})
    assert not br.status(a)[0]["enabled"]


def test_replaced_task_cannot_enable_new_topics(books):
    a, b, ka, kb = books
    (card,) = task_questions.pending(a)
    br.propose(a, ka, kb["address"], ["other"])
    with pytest.raises(br.RemError):
        task_questions.answer(a, card["task"], card["revision"], "Enable nightly")
    assert not br.status(a)[0]["enabled"]


def test_existing_never_wins(books):
    a, b, ka, kb = books
    approve(a)
    nodes.set_never(a, "agents/team", "product")
    with maintenance_lock(a):
        assert br.run(a, ka, lambda *args: pytest.fail("denied"))["sent"] == 0
