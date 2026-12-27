"""Citations can render a conversation without querying the original provider."""

import sqlite3

import pytest

from connectonion.rem import chat, store
from connectonion.rem.files import state_path, write_json
from connectonion.rem.reader_model import cited_context


def _wechat(number, role="other", chat_id="room-1"):
    return dict(
        source=f"wechat:{number:012x}",
        correspondent=chat_id,
        speaker="Mia" if role == "other" else "user",
        role=role,
        timestamp=f"2026-04-10T09:0{number}:00+00:00",
        text=f"Line {number}",
    )


def _page(ids):
    return {"text": "# Page\n\n## Sources\n" + "\n".join(f"- [{i}] {key}" for i, key in enumerate(ids, 1))}


def test_chat_index_retains_only_citations_and_separates_rooms(tmp_path):
    items = [_wechat(1), _wechat(2, "user"), _wechat(3, chat_id="room-2"), _wechat(4)]
    ids = [row["source"] for row in items[:3]]
    chat.retain_wechat_originals(tmp_path, items, set(ids))
    store.refresh(tmp_path)
    with sqlite3.connect(store.db_path(tmp_path)) as db:
        rows = db.execute("select id,thread,direction,body from source_messages order by id").fetchall()
    assert [r[0] for r in rows] == ids
    assert rows[0][1] == rows[1][1] != rows[2][1]
    assert "room-1" not in rows[0][1]
    assert rows[1][2:] == ("outgoing", "Line 2")
    assert not cited_context(tmp_path, [_page(ids)])
    visible = cited_context(tmp_path, [_page(ids)], private=True)
    assert visible[ids[1]]["direction"] == "outgoing"
    assert visible[ids[0]]["thread"] == rows[0][1]
    state_path(tmp_path, "chat-sources/000000000001.json").unlink()
    assert ids[0] not in cited_context(tmp_path, [_page(ids)], private=True)
    store.refresh(tmp_path)
    with sqlite3.connect(store.db_path(tmp_path)) as db:
        assert db.execute("select count(*) from source_messages").fetchone()[0] == 2


@pytest.mark.parametrize("provider", ["gmail", "outlook"])
def test_a_cited_mail_opens_from_the_notebook_with_or_without_an_index(tmp_path, provider):
    """#2626: four saved originals could not be opened because the index had no row for them."""
    import hashlib

    from connectonion.rem import mail_store

    assert mail_store.save(tmp_path, provider, "m1", {
        "date": "2026-10-04T12:30:00Z", "from": "Mia <mia@example.test>", "to": ["you@example.test"],
        "cc": ["team@example.test"], "subject": "Plan"}, "Initial", thread="a")["body"] == "Initial"
    cited = [f"{provider}:m1", f"{provider}:{hashlib.sha256(b'm1').hexdigest()[:12]}"]
    state_path(tmp_path, "map.json").parent.mkdir(exist_ok=True)
    write_json(state_path(tmp_path, "map.json"), {"owner": {"addresses": ["you@example.test"]}})

    def check():
        found = cited_context(tmp_path, [_page(cited)], private=True)
        for source in cited:
            assert found[source]["excerpt"] == "Initial" and found[source]["subject"] == "Plan"
            assert found[source]["thread"] == f"mail:{provider}:a" and found[source]["direction"] == "incoming"
            assert found[source]["participants"]["cc"] == ["team@example.test"]

    check()  # no index at all
    store.refresh(tmp_path)
    check()
    with sqlite3.connect(store.db_path(tmp_path)) as db:
        assert db.execute("select id from messages").fetchall() == [(f"{provider}:m1",)]
        assert db.execute("select count(*) from source_messages").fetchone() == (0,)  # one copy, in the notebook
        db.execute("delete from messages")
    check()  # an index that lost the row


def test_legacy_chat_does_not_infer_room_or_direction(tmp_path):
    ids = [_wechat(i)["source"] for i in (1, 2)]
    for source in ids:
        path = state_path(tmp_path, "chat-sources/" + source.split(":")[1] + ".json")
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json(path, dict(source=source, excerpt="Original", sender="Mia", truncated=False))
    store.refresh(tmp_path)
    with sqlite3.connect(store.db_path(tmp_path)) as db:
        db.execute("drop table source_messages")
    assert store.prepare_reader_index(tmp_path)
    contexts = cited_context(tmp_path, [_page(ids)], private=True)
    assert [contexts[key]["thread"] for key in ids] == ids
    assert {c["direction"] for c in contexts.values()} == {"unknown"}
    assert not cited_context(tmp_path, [_page(ids)])


def test_equal_provider_ids_do_not_collide(tmp_path):
    from tests.utils.rem_mail import save_mail

    for provider in ("gmail", "outlook"):
        save_mail(tmp_path, provider, "same", body=provider + " original", thread="shared")
    ids = ["gmail:same", "outlook:same"]
    store.refresh(tmp_path)
    contexts = cited_context(tmp_path, [_page(ids)], private=True)
    assert [contexts[key]["excerpt"] for key in ids] == ["gmail original", "outlook original"]
    assert contexts[ids[0]]["thread"] != contexts[ids[1]]["thread"]


def test_wechat_history_pages_from_middle_and_never_crosses_rooms(tmp_path):
    from connectonion.rem.source_messages import wechat_history

    items = [_wechat(i) for i in range(1, 9)]
    for item in items:
        item["timestamp"] = items[0]["timestamp"]
    items.append(_wechat(9, chat_id="other"))
    ids = [m["source"] for m in items]
    chat.retain_wechat_originals(tmp_path, items, set(ids))
    store.refresh(tmp_path)
    anchor = ids[4]
    assert wechat_history(tmp_path, anchor, private=False) is None
    assert wechat_history(tmp_path, anchor, private=True, cursor=ids[-1], side="before") is None
    result = wechat_history(tmp_path, anchor, private=True, limit=2)
    assert [row["id"] for row in result["messages"]] == ids[2:7]
    assert result["before"] and result["after"]
    for side, cursor, keys in (("before", ids[2], ids[:2]), ("after", ids[6], [ids[7]])):
        part = wechat_history(tmp_path, anchor, private=True, cursor=cursor, side=side, limit=2)
        assert [row["id"] for row in part["messages"]] == keys
        assert not part[side]
    state_path(tmp_path, "chat-sources/000000000004.json").unlink()
    assert ids[3] not in [m["id"] for m in wechat_history(tmp_path, anchor, private=True)["messages"]]


def test_restore_chat_requires_exact_retained_original(tmp_path):
    items = [_wechat(1), _wechat(2), _wechat(3)]
    for item in items:
        original = dict(
            source=item["source"], sender=item["speaker"], time=item["timestamp"], excerpt=item["text"], truncated=False
        )
        path = state_path(tmp_path, "chat-sources/" + item["source"][7:] + ".json")
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json(path, original)
    items[1]["text"] = "Different"
    items[2]["timestamp"] = "2024-05-05"
    chat.retain_wechat_originals(tmp_path, items, {m["source"] for m in items})
    contexts = [chat.wechat_context(tmp_path, m["source"], True) for m in items]
    assert contexts[0]["direction"] == "incoming"
    assert all("thread" not in c for c in contexts[1:])
    assert contexts[1]["excerpt"] == "Line 2"


def test_small_wechat_quotes_survive_a_full_mail_budget(tmp_path):
    from tests.utils.rem_mail import save_mail

    item = _wechat(1)
    chat.retain_wechat_originals(tmp_path, [item], {item["source"]})
    save_mail(tmp_path, "gmail", "large", body="x" * 300, thread="t")
    store.refresh(tmp_path)
    records = [_page(["gmail:large", item["source"]])]
    result = cited_context(tmp_path, records, budget=100, private=True)
    assert result[item["source"]]["excerpt"] == "Line 1"
    assert len(result["gmail:large"]["excerpt"]) == 94
