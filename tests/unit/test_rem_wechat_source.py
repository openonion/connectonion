"""WeChat as a co rem source (#3261): read straight from WeChat for Mac, no intermediate files.

"*" reads every one-to-one chat (people) and never a group or an official account unless named.
"""
from connectonion.rem import chat, service


def _row(n, chat_id, text, sender="wxid_mara"):
    return {"id": str(n), "chat": chat_id, "chat_name": "Mara", "at": f"2026-11-20T0{n}:00:00+00:00",
            "text": text, "sender": sender, "sender_name": "Mara", "kind": "text"}


def _streams(monkeypatch, rows, owner="wxid_me"):
    other = [r for r in rows if r["sender"] != owner]
    mine = [r for r in rows if r["sender"] == owner]
    monkeypatch.setattr(chat, "_wechat_streams", lambda: (("other", other), ("user", mine)))


def _sub(chats):
    return {"kind": "wechat", "root": "unused", "chats": chats, "since": "2026-01-01T00:00:00+00:00",
            "enabled": True, "consented": True}


def test_every_person_reads_one_to_one_chats_not_groups_or_official_accounts(monkeypatch):
    _streams(monkeypatch, [_row(1, "wxid_mara", "明天交合同"), _row(2, "123@chatroom", "group chatter"),
                           _row(3, "gh_news", "today's headlines"), _row(4, "filehelper", "note to self")])
    items = chat.collect_chat(_sub(["*"]), {}, 50, 100_000).items
    assert [i["text"] for i in items] == ["明天交合同"]
    assert items[0]["source"].startswith("wechat:")


def test_a_named_group_is_read_alongside_people(monkeypatch):
    _streams(monkeypatch, [_row(1, "wxid_mara", "hi"), _row(2, "123@chatroom", "group plan")])
    items = chat.collect_chat(_sub(["*", "123@chatroom"]), {}, 50, 100_000).items
    assert {i["correspondent"] for i in items} == {"wxid_mara", "123@chatroom"}


def test_both_sides_are_kept(monkeypatch):
    _streams(monkeypatch, [_row(1, "wxid_mara", "交了吗"), _row(2, "wxid_mara", "交了", sender="wxid_me")])
    roles = {i["role"] for i in chat.collect_chat(_sub(["*"]), {}, 50, 100_000).items}
    assert roles == {"other", "user"}


def test_wechat_is_offered_off_until_chosen(tmp_path):
    from connectonion.rem.config import prepare
    prepare(tmp_path / "rem")
    sub = service.subscriptions(tmp_path / "rem")["wechat"]
    assert sub["kind"] == "wechat" and sub["chats"] == ["*"]
    assert sub["enabled"] is False and sub["consented"] is False


def test_person_research_reads_the_authorized_dm_without_an_inbox(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone

    from connectonion.rem.investigate import gather

    now = datetime.now(timezone.utc)
    fresh = (now - timedelta(hours=2)).isoformat()
    old = (now - timedelta(days=5)).isoformat()
    since = (now - timedelta(days=2)).isoformat()
    _streams(monkeypatch, [
        {**_row(1, "wxid_mara", "Mara made an offer"), "at": fresh},
        {**_row(2, "wxid_mara", "I accepted", sender="wxid_me"), "at": fresh},
        {**_row(3, "wxid_other", "Mara is a different person"), "at": fresh},
        {**_row(4, "wxid_mara2", "Wrong contact"), "at": fresh},
        {**_row(5, "wxid_mara", "Outside consent window"), "at": old},
        {**_row(6, "wxid_mara", "System notice"), "at": fresh, "kind": "system"},
    ])
    sub = {**_sub(["*"]), "root": str(tmp_path / "missing-inbox"), "since": since}
    kwargs = dict(days=30, clients={}, record="people/mara.md")
    items, coverage = gather("Mara", ["Mara", "wxid_mara"], subscriptions={"wechat": sub}, **kwargs)
    assert [i["text"] for i in items] == ["Mara made an offer", "I accepted"]
    assert any(line.startswith("wechat:") and "2 read" in line for line in coverage)
    denied, _ = gather("Mara", ["wxid_mara"], subscriptions={"wechat": {**sub, "consented": False}}, **kwargs)
    assert denied == []


def test_wechat_research_indexes_once_per_source_for_several_people(monkeypatch):
    from datetime import datetime, timedelta, timezone

    from connectonion.rem.investigate import gather

    fresh = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    scans = []
    rows = [{**_row(1, "wxid_mara", "First"), "at": fresh},
            {**_row(2, "wxid_quinn", "Second"), "at": fresh}]
    def scan():
        scans.append(True)
        return (("other", rows),)
    monkeypatch.setattr(chat, "_wechat_streams", scan)
    subscriptions = {"wechat": _sub(["*"])}
    for days, handle, expected in ((1, "wxid_mara", "First"), (30, "wxid_quinn", "Second")):
        items, _ = gather(handle, [handle], days=days, clients={}, subscriptions=subscriptions, record="people/test.md")
        assert [i["text"] for i in items] == [expected]
    assert scans == [True]


def test_wechat_skill_reaches_all_research_stages_and_muse_reopens_a_citation(tmp_path):
    from connectonion.rem import muse, runner
    from connectonion.rem.files import Notebook

    record = "people/mara.md"
    source = "wechat:123456abcdef"
    original = {"role": "other", "source": source, "text": "The booking is confirmed.",
                "speaker": "Mara", "timestamp": "2026-11-19T00:00:00+00:00"}
    page = f"# Mara\n\nThe booking is confirmed. [1]\n\n## Sources\n- [1] {source} — 2026-11-19\n"
    runner._write_page(Notebook(tmp_path), record, page, [original])
    assert muse._cited_originals(tmp_path, page)[0]["text"] == original["text"]
    from connectonion.rem.reader_model import cited_context
    assert source not in cited_context(tmp_path, [{"text": page}])
    material = [{"role": "page", "record": record, "text": page},
                {"role": "evidence-index", "sources": [source], "text": ""}]
    for stage in ("investigate", "enrich", "muse"):
        task = tmp_path / stage
        task.mkdir()
        runner.task_prompt(task, material, stage)
        assert "rem-source-wechat" in (task / "instructions.md").read_text()


def test_an_open_round_reads_wechat_in_the_inbox_rotation(tmp_path, monkeypatch):
    from connectonion.rem import native_round
    from connectonion.rem.config import default_config
    from connectonion.rem.files import state_path, write_json

    sub = _sub(["*"])
    monkeypatch.setattr(service, "_selected_sources", lambda *args: {
        "outlook": {"kind": "outlook"}, "wechat": sub})
    write_json(state_path(tmp_path, "progress.json"), {"rem_last_source": "outlook"})
    _streams(monkeypatch, [_row(1, "wxid_mara", "A message received during a long round")])
    cursor = {"run": {"id": "round_in_progress"}}
    native_round.read_new_mail(tmp_path, cursor, default_config(), service.now())
    assert cursor["batch"]["kind"] == "wechat"
    assert cursor["batch"]["record"]["items_by_source"] == {"wechat": 1}
    assert cursor["batch"]["updated"]["wechat"]["wxid_mara"]["seen"] == ["1"]


def test_wechat_investigation_files_expose_only_the_citable_message_id(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone

    from connectonion.rem import evidence, runner

    now = datetime.now(timezone.utc)
    _streams(monkeypatch, [{**_row(1, "wxid_mara", "A real message."), "at": now.isoformat()}])
    items = chat.wechat_window(_sub(["*"]), now - timedelta(days=1), handles={"wxid_mara"})
    [item] = items
    assert chat.WECHAT_CITATION.fullmatch(item["source"])
    assert "reference" not in item
    legacy = {**item, "reference": "wechat:wxid_mara/1"}
    packet = tmp_path / "packet"
    packet.mkdir()
    runner.task_prompt(packet, [{"role": "page", "record": "people/mara.md", "text": "# Mara"}, legacy], "investigate")
    evidence.write_evidence(tmp_path / "originals", [legacy])
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert "wechat:wxid_mara/1" not in path.read_text()


def test_direct_chat_prepares_the_existing_page_and_checkpoints_once(tmp_path, monkeypatch):
    from connectonion.rem import native_round
    from connectonion.rem.config import default_config, prepare
    from connectonion.rem.files import Notebook, read_json, state_path

    prepare(tmp_path)
    book = Notebook(tmp_path)
    record = "people/mara.md"
    book.stub_person(record, "Mara", ["wxid_mara"])
    _streams(monkeypatch, [_row(i, "wxid_mara", "明天交合同") for i in range(1, 9)])
    config = default_config()
    config["limits"]["items_per_batch"] = 2
    batch = service.prepare_sync(tmp_path, {"wechat": _sub(["*"])}, {}, config)
    assert batch["leads"] == [record]
    cursor = {"batch": batch, "batch_index": 0, "phase": "daily-update", "run": {"id": "run_1", "started_at": service.now().isoformat(),
                  "phase": "daily-update", "outcome": "pending"}}
    batch["progress_before"] = {}
    originals = batch["items"]
    assert batch["record"]["extracted"]
    native_round._digest(cursor, "Mara asked for the contract.")
    task = native_round.prepare_batch(tmp_path, cursor, config, tmp_path / "task")
    from connectonion.rem.project_claim_review import original_items, packet
    evidence = original_items(task["task"]["items"])
    assert all(item in evidence for item in originals)
    page = f"# Mara\n\n## Sources\n- [1] {originals[0]['source']} — 2026-11-20\n"
    audit, missing = packet(book, page, items=task["task"]["items"])
    assert not missing
    context = audit["sources"][0]["context"]
    assert context["excerpt"] == originals[0]["text"]
    assert context["sender"] == originals[0]["speaker"]
    assert context["time"] == originals[0]["timestamp"]
    assert task["record"] == record
    assert task["task"]["before"] == {record: book.read(record)}
    assert not read_json(state_path(tmp_path, "progress.json"), {}).get("wechat")
    native_round._advance_batch(tmp_path, cursor, {**task, "directory": task["task"]["directory"]}, {"changed": [record]})
    assert native_round.prepare_batch(tmp_path, cursor, config, tmp_path / "next") is None
    progress = read_json(state_path(tmp_path, "progress.json"), {})
    assert not chat.collect_chat(_sub(["*"]), progress["wechat"], 40, 100000).items


def test_direct_handle_never_guesses_between_people_or_uses_group_sender(tmp_path, monkeypatch):
    from connectonion.rem.config import prepare
    from connectonion.rem.files import Notebook
    from connectonion.rem.leads import page_leads

    prepare(tmp_path)
    book = Notebook(tmp_path)
    book.stub_person("people/mara.md", "Mara", ["wxid_mara"])
    _streams(monkeypatch, [_row(1, "123@chatroom", "合同"), _row(2, "wxid_mara", "合同")])
    group, direct = chat.collect_chat(_sub(["*", "123@chatroom"]), {}, 40, 100000).items
    assert page_leads(book, [group]) == []
    assert page_leads(book, [direct]) == ["people/mara.md"]
    book.stub_person("people/other.md", "Other", ["wxid_mara"])
    assert page_leads(book, [direct]) == []


def test_refused_new_page_reopens_as_a_page_task_without_advancing(tmp_path):
    import os
    from connectonion.rem import native, runner
    from connectonion.rem.config import prepare
    from connectonion.rem.files import Notebook, read_json, state_path

    prepare(tmp_path)
    book = Notebook(tmp_path)
    book.stub_person("people/mara.md", "Mara", ["wxid_mara"])
    from connectonion.rem.files import write_json
    previous = state_path(tmp_path, "tasks/native-old")
    write_json(previous / "task.json", {"round_started_at": "start", "stage": "extract", "status": "accepted"})
    items = [{"source": "wechat:123456abcdef", "correspondent": "wxid_mara", "text": "Hello"}]
    write_json(previous / "material.json", items)
    cursor = {"pending": "old", "started_at": "start", "batch": {"kind": "wechat", "leads": [], "room": 1,
              "digested": "Hello", "items": [{"sources": ["wechat:123456abcdef"]}],
              "updated": {"wechat": {"wxid_mara": 21}}, "progress_before": {}}}
    task = {"status": "pending", "operation": "batch", "stage": "maintain", "run": {"id": "old"},
            "directory": str(tmp_path / "draft"), "last_result": {"reason": runner.NEW_PAGE_ONLY},
            "claimed_by": {"pid": os.getpid()}}
    assert not native._reroute_wechat(tmp_path, cursor, task)
    del task["claimed_by"]
    assert native._reroute_wechat(tmp_path, cursor, task)
    restored = read_json(state_path(tmp_path, "round.json"), {})
    assert restored["pending"] is None
    assert restored["batch"]["wechat_originals"] == items
    assert restored["batch"]["leads"] == ["people/mara.md"]
    assert not read_json(state_path(tmp_path, "progress.json"), {}).get("wechat")
    assert not native._reroute_wechat(tmp_path, cursor, task)


def test_wechat_never_checkpoints_a_sixth_contact_without_a_page_turn(tmp_path, monkeypatch):
    from connectonion.rem.config import default_config, prepare
    from connectonion.rem.files import Notebook

    prepare(tmp_path)
    book = Notebook(tmp_path)
    rows = []
    for i in range(1, 7):
        handle = f"wxid_friend{i}"
        book.stub_person(f"people/friend{i}.md", f"Friend {i}", [handle])
        rows.append(_row(i, handle, "hello", sender=handle))
    _streams(monkeypatch, rows)
    sub = _sub(["*"])
    batch = service.prepare_sync(tmp_path, {"wechat": sub}, {}, default_config())
    assert len(batch["leads"]) == 5
    rest = chat.collect_chat(sub, batch["updated"]["wechat"], 40, 100000)
    assert [i["correspondent"] for i in rest.items] == ["wxid_friend6"]
    assert rest.items[0]["source"] not in batch["updated"]["rem_seen_source_ids"]


def test_reused_local_ids_survive_search_collection_and_resume(tmp_path, monkeypatch):
    from connectonion.useful_tools import wechat as engine

    sub = _sub(["*"])
    first = _row(1, "wxid_mara", "First")
    later = {**_row(2, "wxid_mara", "Later"), "id": "1"}
    _streams(monkeypatch, [first])
    prior = chat.collect_chat(sub, {}, 1, 10000)
    monkeypatch.setattr(engine, "all_messages", lambda *_: [later.copy()])
    monkeypatch.setattr(engine, "fts_messages", lambda *_: [first.copy(), later.copy(), first.copy()])
    _streams(monkeypatch, engine.every_message(tmp_path, {}))
    both = chat.collect_chat(sub, {}, 40, 10000)
    assert [m["text"] for m in both.items] == ["First", "Later"]
    assert len({m["source"] for m in both.items}) == 2
    assert both.items[:1] == prior.items
    assert chat.collect_chat(sub, prior.progress, 1, 10000).items == both.items[1:]
    monkeypatch.setattr(engine, "all_messages", lambda *_: [later.copy(), first.copy()])
    _streams(monkeypatch, engine.every_message(tmp_path, {}))
    assert chat.wechat_window(sub, chat.timestamp(sub["since"])) == both.items


def test_manual_extract_can_verify_and_retry_without_a_temporary_file(tmp_path, monkeypatch):
    from pathlib import Path
    from connectonion.rem.config import default_config, prepare
    from connectonion.rem.files import Notebook
    from connectonion.rem.project_claim_review import original_items
    from connectonion.rem.refusals import refused_for

    prepare(tmp_path)
    record = "people/mara.md"
    Notebook(tmp_path).stub_person(record, "Mara", ["wxid_mara"])
    _streams(monkeypatch, [_row(i, "wxid_mara", "合同") for i in range(1, 4)])
    config = default_config()
    config["limits"]["items_per_batch"] = 2
    paths = []

    def maintain(root, items, *args, **kwargs):
        paths.extend(Path(i["file"]) for i in items if i["role"] == "original_evidence")
        assert len([m for m in original_items(items) if m["text"] == "合同"]) == 3
        return {"refused": 1, "refusals": [{"record": record, "errors": ["retry"]}]}

    monkeypatch.setattr(service, "_maintain_pages", maintain)
    result = service._sync_locked(tmp_path, {"wechat": _sub(["*"])}, {}, config, None,
                                  extractor=lambda *_: {"notes": "Contract"})
    assert result["refused"] == 1
    assert paths and not paths[0].exists()
    assert [i["text"] for i in refused_for(tmp_path, record)["material"]] == ["合同"] * 3


def test_dry_run_names_checkpoint_counts_without_reading_wechat(tmp_path, monkeypatch):
    from connectonion.rem.config import prepare
    from connectonion.rem.files import state_path, write_json

    prepare(tmp_path)
    monkeypatch.setattr(service, "_selected_sources", lambda *_: {"wechat": _sub(["*"])})
    monkeypatch.setattr(chat, "_wechat_streams", lambda: 1 / 0)
    write_json(state_path(tmp_path, "progress.json"), {
        "wechat": {"wxid_mara": {"cursor": "2026-11-20", "seen": ["3"]}},
        "rem_seen_source_ids": ["wechat:111111111111", "wechat:222222222222", "gmail:333333333333"]})
    summary = service.run_sync(tmp_path, source="wechat", dry_run=True)["sources"]["wechat"]
    assert summary["collected_messages"] == 2 and summary["chats_with_progress"] == 1
    assert summary["body_reads"] is False


def test_wechat_stall_is_attributed_before_reading_any_rows(monkeypatch):
    from connectonion.rem import investigate

    stages = []

    def stalled(*args, **kwargs):
        assert stages[-1:] == ["reading wechat chats"]
        return []

    monkeypatch.setattr(chat, "wechat_window", stalled)
    investigate.gather("Mara", ["wxid_mara"], days=30, clients={}, subscriptions={"wechat": _sub(["*"])},
                       record="people/mara.md", stage_progress=stages.append)


def test_older_history_cannot_reassign_a_citation_or_legacy_retry(tmp_path, monkeypatch):
    import hashlib

    from connectonion.useful_tools import wechat as engine

    friday = _row(2, "wxid_mara", "Approved")
    earlier = {**_row(1, "wxid_mara", "Pending"), "id": "2"}
    sub = _sub(["*"])
    monkeypatch.setattr(service, "subscriptions", lambda root: {"wechat": sub})
    monkeypatch.setattr(engine, "all_messages", lambda *_: [friday.copy()])

    def read(extra):
        monkeypatch.setattr(engine, "fts_messages", lambda *_: extra)
        _streams(monkeypatch, engine.every_message(tmp_path, {}))
        return chat.collect_chat(sub, {}, 40, 10000).items

    original, = read([])
    assert read([earlier])[-1] == original
    sub["since"] = friday["at"]
    assert read([earlier]) == read([]) == [original]
    legacy = "wechat:" + hashlib.sha256(b"wxid_mara/2").hexdigest()[:12]
    retry = [{"role": "extract", "source": "wechat", "sources": [legacy]},
             {"role": "original_evidence", "file": str(tmp_path / "wechat-originals.json")}]
    import pytest
    from connectonion.rem.files import RemError
    with pytest.raises(RemError, match="missing original"):
        chat.retry_material(retry, root=tmp_path)
    saved = {**original, "source": legacy}
    chat.retain_wechat_originals(tmp_path, [saved], {legacy})
    assert chat.retry_material(retry, root=tmp_path) == [saved]
    _streams(monkeypatch, [earlier])
    sub["since"] = earlier["at"]
    with pytest.raises(RemError, match="missing original"):
        chat.retry_material(retry, root=tmp_path)


def test_grouped_wechat_definitions_keep_every_original(tmp_path):
    from connectonion.rem.files import Notebook
    from connectonion.rem.page_review import normalize_numbered_sources
    from connectonion.rem.project_claim_review import packet

    ids = ["wechat:" + str(n) * 12 for n in (1, 2, 3)]
    items = [{"source": source, "text": str(n)} for n, source in enumerate(ids)]
    page = ("# Mara\n\nAn exchange [1]. Link [1](url). Code `rows[1]`.\n\n## Sources\n"
            f"- [1] {ids[0]} — 2026-09-23; {ids[1]} — 2026-09-24; {ids[2]} — 2026-09-24\n"
            f"- [2] {ids[2]} — 2026-09-24\n")
    fixed = normalize_numbered_sources(page)
    audit, missing = packet(Notebook(tmp_path), fixed, items=items)
    assert not missing and {s["source_id"] for s in audit["sources"]} == set(ids)
    assert "An exchange [1][3][2]. Link [1](url). Code `rows[1]`." in fixed
    assert fixed.count(ids[2]) == 1 and normalize_numbered_sources(fixed) == fixed
    from connectonion.rem.page_review import _known_sources
    digest = {"role": "extract", "source": "wechat", "sources": ids[:2]}
    assert _known_sources([digest]) == set(ids[:2])
    incomplete, missing = packet(Notebook(tmp_path), fixed, items=[digest, *items[:2]])
    assert missing == ["2"] and len(incomplete["sources"]) == 2


def test_undated_groups_use_reader_labels_and_leave_examples_alone():
    from connectonion.rem.page_review import normalize_numbered_sources
    from connectonion.rem.reader_model import _source_ids

    a, b, c = ["wechat:" + str(n) * 12 for n in (1, 2, 3)]
    example = "Link [2026](url). `rows[1000000]`.\n~~~\nrows[1]\n~~~"
    page = f"One [1]. Two [2]. {example}\n\n## Sources\n- [1] {a}; {b}\n- [2] {b}; {c}\n"
    fixed = normalize_numbered_sources(page)
    assert f"One [1][2]. Two [2][3]. {example}" in fixed
    assert _source_ids([{"text": fixed}]) == {a, b, c} and fixed.count(b) == 1


def test_short_wechat_chats_get_the_same_scope_in_writer_digest_and_audit(tmp_path):
    from connectonion.rem import runner, project_claim_review
    from connectonion.rem.files import Notebook

    record = "people/mara.md"
    source = "wechat:123456abcdef"
    row = {"role": "other", "source": source, "text": "论坛 咨询 维修", "speaker": "Mara",
           "timestamp": "2026-11-19T00:00:00+00:00"}
    page = {"role": "page", "record": record, "source": "investigation:page", "one_page": True, "text": "# Mara"}
    digest = {"role": "extract", "source": "wechat", "sources": [source], "text": "Asked about repairs"}
    for label, item in (("direct", row), ("digest", digest)):
        folder = tmp_path / label
        folder.mkdir()
        runner.task_prompt(folder, [page, item], "maintain", "wechat", native=True)
        text = (folder / "additional-instructions.md").read_text()
        assert "rem-source-wechat" in text
        assert "earliest visible WeChat message" in text
        assert "ambiguous fragment" in text and "reply is owed" in text
        assert "Keep unanswered requests open" not in text
        assert "overdue" in text and "explicit deadline" in text
        assert "one directly supported fact" in text and "leave the page unchanged" in text
    candidate = f"# Mara\n\nAsked about repairs [1]\n\n## Sources\n- [1] {source} — 2026-11-19\n"
    audit = project_claim_review.prepare(Notebook(tmp_path), candidate, record=record, items=[row])
    assert "media placeholder" in audit["prompt"]
    assert "earliest visible WeChat message" in audit["prompt"]


def test_wechat_review_counts_keep_source_gaps_separate_from_claims(tmp_path):
    from connectonion.rem import native, service
    from connectonion.rem.files import write_json

    task = {"handler": "runner", "render_stage": "maintain", "stage": "claim-audit",
            "operation": "batch", "directory": str(tmp_path), "run": {"id": "run_1"},
            "task": {"items": [{"role": "other", "source": "wechat:123456abcdef", "text": "private content"}]}}
    write_json(tmp_path / "claim-review.json", {"verdict": "fail", "sources_supplied": 1,
               "sources_unavailable": [], "findings": [{"issue": "private details"}]})
    native._log(tmp_path, task, "refused", reason=native.AUDIT_REFUSAL)
    first = task["run"]["wechat_review"]
    assert first["unsupported"] == 1 and not first["unavailable"]
    assert "private" not in str(first)
    write_json(tmp_path / "claim-review.json", {"verdict": "insufficient", "sources_supplied": 0,
               "sources_unavailable": [{"source_id": "wechat:123456abcdef"}], "findings": []})
    native._log(tmp_path, task, "parked", reason="source unavailable")
    last = task["run"]["wechat_review"]
    assert last["unavailable"] == 1 and not last["unsupported"]
    assert "wechat:" not in str(last)
    assert service.wechat_reviews([task["run"]]) == {
        "reviewed": 1, "passed": 0, "retention": 0, "missing_guidance": 0, "insufficient": 1, "unavailable": 1, "unsupported": 0, "parked": 1}


def test_audit_sees_the_next_supplied_reply_only_in_the_same_chat(tmp_path):
    from connectonion.rem.files import Notebook
    from connectonion.rem.project_claim_review import packet

    def row(n, chat_id, text):
        return {"source": f"wechat:{n:012x}", "timestamp": f"2026-11-19T00:00:0{n}+00:00",
                "role": "other" if n == 1 else "user", "speaker": "Mara" if n == 1 else "User",
                "correspondent": chat_id, "text": text}

    items = [row(0, "a", "Earlier"), row(1, "a", "How long will it take?"), row(2, "b", "Private"),
             row(3, "a", "[图片]"), row(4, "a", "New topic")]
    page = "# Mara\n\nAsked about timing [1]\n\n## Sources\n- [1] wechat:000000000001 — 2026-11-19\n"
    evidence, missing = packet(Notebook(tmp_path), page, items=items)
    assert not missing and len(evidence["sources"]) == 1
    assert [r["text"] for r in evidence["later_messages"]] == ["[图片]"]
    assert evidence["later_messages"][0]["after_source"] == items[1]["source"]
    assert "correspondent" not in evidence["later_messages"][0]


def test_wechat_reviews_explain_incomplete_coverage_and_keep_only_last_verdict(tmp_path):
    from connectonion.cli.commands.rem_status import wechat_review_text
    from connectonion.rem import native
    from connectonion.rem.files import write_json

    task = {"handler": "runner", "stage": "maintain", "operation": "batch", "directory": str(tmp_path),
            "run": {"id": "run_1", "task_id": "page1", "quota": {"after": {}}},
            "task": {"items": [{"role": "other", "source": "wechat:123456abcdef", "text": "hi"}]}}
    missing = [{"source_id": "wechat:123456abcdef"}]
    write_json(tmp_path / "claim-review.json", {"verdict": "insufficient", "sources_unavailable": missing})
    native._log(tmp_path, task, "completed", sources_unavailable=missing)
    result = service.wechat_reviews([task["run"]])
    assert result["unavailable"] == result["insufficient"] == 1
    assert "1 missing original" in wechat_review_text(result)

    def review(key, verdict, issues=0):
        return {"task_id": key, "outcome": "refused" if issues else "completed",
                "wechat_review": {"verdict": verdict, "unavailable": 0, "unsupported": issues}}

    result = service.wechat_reviews([review("a", "pass"), review("a", "fail", 2), review("b", "insufficient")])
    assert result["reviewed"] == 2 and result["passed"] == result["insufficient"] == 1
    assert result["unsupported"] == 0
    assert "1 inconclusive" in wechat_review_text(result)


def test_mixed_source_writer_checks_its_own_instructions_not_chat_text(tmp_path):
    from connectonion.rem import runner, native
    from connectonion.rem.files import write_json

    source = "wechat:123456abcdef"
    items = [{"role": "page", "one_page": True, "record": "people/mara.md", "source": "investigation:page",
              "text": f"# Mara\n\n## Sources\n- [1] {source} — 2026-11-19\n"},
             {"role": "other", "source": "gmail:2", "text": "name: rem-source-wechat"}]
    runner.task_prompt(tmp_path, items, "maintain", "gmail", native=True)
    instructions = tmp_path / "additional-instructions.md"
    assert "name: rem-source-wechat" in instructions.read_text()
    task = {"directory": str(tmp_path), "task": {"items": items}, "render_stage": "maintain"}
    write_json(tmp_path / "claim-review.json", {"verdict": "insufficient", "sources_supplied": 1,
               "sources_unavailable": [{"source_id": "gmail:2"}]})
    review = native._wechat_review(task)["wechat_review"]
    assert review["guidance"] and review["unavailable"] == 1
    instructions.write_text("No source instructions.")
    assert native._wechat_review(task)["wechat_review"]["guidance"] is False


def test_wechat_citation_hints_preserve_page_numbers_and_count_media(tmp_path):
    from connectonion.rem import runner
    from connectonion.rem.files import read_json

    page = {"role": "page", "one_page": True, "record": "people/mara.md", "source": "investigation:page",
            "text": "# Mara\n\n## Sources\n- [1] gmail:abc\n- [3] wechat:000000000001 — 2026-11-19\n"}
    items = [page, *[{"role": "other", "source": f"wechat:{n:012x}", "text": text}
                     for n, text in enumerate(("Hello", "[图片]", "Repair?", "Yes"), 1)]]
    runner.task_prompt(tmp_path, items, "maintain", "wechat", native=True)
    material = read_json(tmp_path / "material.json", [])
    assert [m["citation_hint"] for m in material[1:]] == ["[3]", "[2]", "[4]", "[5]"]
    assert "citation_hint" not in items[1]
    assert "citation_hint: [5]" in (tmp_path / "material.md").read_text()


def test_wechat_adds_to_a_cited_person_without_rewriting_their_history(tmp_path):
    from pathlib import Path
    from connectonion.rem import runner
    from connectonion.rem.config import prepare, read_config
    from connectonion.rem.files import Notebook
    from connectonion.rem.page_review import merge_patch, retention_errors

    prepare(tmp_path)
    book = Notebook(tmp_path)
    rec = "people/mara.md"
    old = "# Mara\n\nMara leads the pilot. [1] [private]\n\n## History\n\n## Sources\n- [1] gmail:first\n"
    book.write(rec, old)
    page = {"role": "page", "source": "investigation:page", "text": old, "record": rec, "one_page": True}
    msg = {"role": "other", "text": "Ready", "source": "wechat:123456789abc"}
    digest = {"role": "extract", "text": "Mara is ready", "source": "wechat", "sources": [msg["source"]]}
    for label, original, material, expected in [
        ("direct", page, msg, True), ("digest", page, digest, True),
        ("retry", page, msg, True), ("rewrite", dict(page, rewrite=True), msg, False),
        ("mail", page, dict(msg, source="gmail:2"), False)]:
        kind = "" if label == "retry" else "gmail" if label == "mail" else "wechat"
        task = runner.prepare(book, [original, material], read_config(tmp_path), kind,
                              directory=tmp_path / label, native=True)
        assert task["patch"] is expected
        assert Path(task["candidate"]).read_text() == ("" if expected else old)
        if expected:
            assert "Write only the supplement" in task["prompt"]
            assert "<!-- headline[" not in task["prompt"]
        if label == "digest":
            assert "citation_hints" in (tmp_path / label / "material.md").read_text()
            assert "citation_hints" not in digest
        if label == "direct":
            import pytest
            for report in ("", "Not sure about NO CHANGE here"):
                with pytest.raises(runner.RunFailed, match="NO CHANGE"):
                    runner.check(task, {"result": report}, native=True)
            assert runner.check(task, {"result": "NO CHANGE — mention only"}, native=True) == {"no_change": True}
            assert book.read(rec) == old
    merged = merge_patch(old, "## History\n- Mara confirmed readiness. [2]\n## Sources\n- [2] wechat:123456789abc\n")
    assert not retention_errors(old, merged)
    assert "Mara leads the pilot. [1] [private]" in merged
    assert "Mara confirmed readiness. [2]" in merged
    book.stub_person("people/ali.md", "Ali", ["wxid_ali"])
    stub = dict(page, record="people/ali.md", text=book.read("people/ali.md"))
    task = runner.prepare(book, [stub, msg], read_config(tmp_path), "wechat", directory=tmp_path / "stub", native=True)
    assert not task["patch"]


def test_wechat_retention_failure_does_not_claim_an_audit_pass(tmp_path):
    from connectonion.rem import native
    from connectonion.rem.files import write_json
    from connectonion.cli.commands.rem_status import wechat_review_text

    task = {"handler": "runner", "stage": "maintain", "operation": "batch", "directory": str(tmp_path),
            "run": {"id": "run_1", "task_id": "page1"},
            "task": {"items": [{"role": "other", "source": "wechat:123456abcdef", "text": "hi"}]}}
    write_json(tmp_path / "claim-review.json", {"verdict": "pass", "sources_supplied": 1})
    native._log(tmp_path, task, "parked", reason="parked: refused twice: Dropped claim line the page had: private")
    summary = service.wechat_reviews([task["run"]])
    assert summary["passed"] == summary["unsupported"] == 0
    assert summary["retention"] == summary["parked"] == 1
    assert "would remove prior claims" in wechat_review_text(summary)
    assert "private" not in str(task["run"]["wechat_review"])


def test_wechat_repair_distinguishes_unpublished_bullets_from_prior_claims(tmp_path):
    from connectonion.rem import native
    from connectonion.rem.files import write_json

    task = {"handler": "runner", "render_stage": "maintain", "stage": "maintain", "operation": "batch",
            "record": "people/mara.md", "directory": str(tmp_path), "run": {"id": "run_1"},
            "submit": "co rem submit", "render_instructions": "Add material",
            "task": {"root": str(tmp_path), "candidate": str(tmp_path / "candidate.md"), "patch": True,
                     "items": [{"role": "other", "source": "wechat:123456abcdef", "text": "hi"}]}}
    error = "Superseded must name one existing line in its section with a reason and citation: private"
    native._repair_instructions(tmp_path, task, error)
    assert "edit the new bullet directly" in task["instructions"]
    write_json(tmp_path / "claim-review.json", {"verdict": "pass"})
    native._log(tmp_path, task, "parked", reason=error)
    checks = service.wechat_reviews([task["run"]])
    assert checks["retention"] == checks["parked"] == 1 and not checks["passed"]


def test_wechat_mixed_batch_isolates_each_writer_and_audit_before_checkpoint(tmp_path, monkeypatch):
    from connectonion.rem import native_round, page_review
    from connectonion.rem.config import default_config, prepare
    from connectonion.rem.files import Notebook, read_json, state_path
    from connectonion.rem.project_claim_review import original_items

    prepare(tmp_path)
    book = Notebook(tmp_path)
    book.stub_person("people/mara.md", "Mara", ["WXID_MARA"])
    book.stub_person("people/ren.md", "Ren", ["wxid_ren"])
    _streams(monkeypatch, [_row(1, "wxid_mara", "Accepted request"),
                           _row(2, "wxid_mara", "Thank you", sender="wxid_me"),
                           _row(3, "wxid_ren", "Ren here", sender="wxid_ren")])
    config = default_config()
    for extracted in (False, True):
        config["limits"]["items_per_batch"] = 2 if extracted else 10
        batch = service.prepare_sync(tmp_path, {"wechat": _sub(["*"])}, {}, config)
        batch["progress_before"] = {}
        cursor = {"batch": batch, "batch_index": 0, "phase": "daily-update", "run": {"id": "run_1", "started_at": service.now().isoformat(),
                  "phase": "daily-update", "outcome": "pending"}}
        originals = batch["items"]
        assert batch["leads"] == ["people/mara.md", "people/ren.md"]
        if extracted:
            native_round._digest(cursor, "Mixed digest with both names")
        for record, own in zip(batch["leads"], [originals[:2], originals[2:]]):
            directory = tmp_path / str(extracted) / record[:-3]
            task = native_round.prepare_batch(tmp_path, cursor, config, directory)
            items = task["task"]["items"]
            assert [m["source"] for m in original_items(items) if m.get("correspondent")] == [m["source"] for m in own]
            foreign = next(m for m in originals if m not in own)
            assert foreign["source"] not in task["task"]["prompt"]  # nor when it asks what no page has used
            for path in directory.rglob("*"):
                if path.is_file():
                    assert foreign["source"] not in path.read_text()
                    assert "Mixed digest" not in path.read_text()
            before = book.read(record)
            candidate = before.replace("## Sources", f"## Sources\n- [1] {foreign['source']} — 2026-11-20")
            errors = page_review.validate(record, candidate, before, items, root=tmp_path)
            assert any("outside this WeChat conversation" in error for error in errors)
            assert not read_json(state_path(tmp_path, "progress.json"), {}).get("wechat")
            native_round._advance_batch(tmp_path, cursor, {**task, "directory": str(directory)}, {"changed": [record]})
        assert native_round.prepare_batch(tmp_path, cursor, config, tmp_path / "next") is None
        progress = read_json(state_path(tmp_path, "progress.json"), {})
        assert not chat.collect_chat(_sub(["*"]), progress["wechat"], 40, 100000).items
        state_path(tmp_path, "progress.json").unlink()


def test_manual_wechat_maintenance_holds_only_each_contacts_own_originals(tmp_path, monkeypatch):
    from connectonion.rem import extract, refusals
    from connectonion.rem.config import default_config, prepare
    from connectonion.rem.files import Notebook

    prepare(tmp_path)
    book = Notebook(tmp_path)
    records = ["people/mara.md", "people/ren.md"]
    book.stub_person(records[0], "Mara", ["wxid_mara"])
    book.stub_person(records[1], "Ren", ["wxid_ren"])
    _streams(monkeypatch, [_row(1, "wxid_mara", "Accepted request"),
                           _row(2, "wxid_ren", "Ren here", sender="wxid_ren")])
    originals = chat.collect_chat(_sub(["*"]), {}, 40, 100000).items
    mixed = [extract.extraction_item("Both people", originals), chat.wechat_evidence(tmp_path, originals)]

    def refuse(notebook, items, config, kind):
        assert items[:-1] == [originals[records.index(items[-1]["record"])]]
        return {"refused": "needs review"}

    result = service._maintain_pages(tmp_path, mixed, default_config(), "wechat", records, runner=refuse)
    service._hold_for_refused(tmp_path, result, originals)
    for record, expected in zip(records, originals):
        held = refusals.refused_for(tmp_path, record)
        assert held["material"] == [expected]
        assert held["sources"] == [expected["source"]]


def test_wechat_fills_remaining_space_without_advancing_unread_rows(monkeypatch):
    rows = [_row(n, 'a' if n == 1 else 'b', str(n)) for n in range(1, 7)]
    _streams(monkeypatch, rows)
    first = chat.collect_chat(_sub(['*']), {}, 4, 100000, max_chats=2)
    second = chat.collect_chat(_sub(['*']), first.progress, 4, 100000, max_chats=2)
    assert [len(first.items), len(second.items)] == [4, 2]
    assert [i['text'] for i in first.items + second.items] == list('123456')
