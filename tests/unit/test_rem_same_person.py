"""Two people pages that may be one person (#2724): code finds them, a model decides."""

import json

import pytest

from connectonion.rem import same_person
from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook, read_json, state_path, write_json


def _person(notebook, record, name, address, written=""):
    notebook.stub_person(record, name, [address], email=address)
    page = notebook.read(record).replace("not investigated yet", "investigated 2026-10-10")
    notebook.write(record, page.replace("## Insight\n", "## Insight\n" + written, 1) if written else page)


@pytest.fixture
def root(tmp_path):
    prepare(tmp_path)
    notebook = Notebook(tmp_path)
    _person(notebook, "people/robin.md", "Robin", "robin@mail.example")
    _person(notebook, "people/robin-hale.md", "Robin Hale", "rhale@work.example", "- Builds sensor kits [1].\n")
    _person(notebook, "people/sam.md", "Sam Ito", "sam@team.example")
    write_json(state_path(tmp_path, "map.json"), {"people": [
        {"record": "people/robin.md", "addresses": ["robin@mail.example"]},
        {"record": "people/robin-hale.md", "addresses": ["rhale@work.example"]},
        {"record": "people/sam.md", "addresses": ["sam@team.example"]}]})
    return tmp_path


def _answer(same, role="their own"):
    def run(workspace, prompt, config, stage):
        assert stage == "same-person" and "Robin Hale" in prompt and "# Are these two pages one person?" in prompt
        return {"result": json.dumps({"same": same, "address_role": role, "reason": "Signs both [1]."}),
                "usage": {"input_tokens": 10}}
    return run


def test_pages_whose_names_are_alike_are_candidates_and_others_are_not(root):
    pairs = same_person.candidates(root)
    assert [pair["pages"] for pair in pairs] == [["people/robin-hale.md", "people/robin.md"]]
    assert pairs[0]["why"] == "one name inside the other"


def test_same_person_waits_for_a_short_owner_command(root, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor, TimeoutError
    from threading import Event
    from connectonion.rem.files import maintenance_lock

    entered = Event()

    def lock(root, **options):
        entered.set()
        return maintenance_lock(root, **options)

    monkeypatch.setattr(same_person, "maintenance_lock", lock)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with maintenance_lock(root):
            future = pool.submit(same_person.judge, root, {}, run=_answer(False))
            assert entered.wait(timeout=3)
            with pytest.raises(TimeoutError):
                future.result(timeout=0.05)
        rows = future.result(timeout=3)
    assert rows[0]["same"] is False


def test_a_page_listing_the_address_another_was_made_from_is_a_candidate_whatever_the_names(root):
    notebook = Notebook(root)
    page = notebook.read("people/sam.md")
    notebook.write("people/sam.md", page.replace("- Email: sam@team.example",
                                                 "- Email: sam@team.example; robin@mail.example [2]"))
    pages = [pair["pages"] for pair in same_person.candidates(root)]
    assert ["people/robin.md", "people/sam.md"] in pages


def test_yes_folds_the_less_written_page_into_the_more_written_one(root):
    rows = same_person.judge(root, {}, run=_answer(True))
    assert rows[0]["kept"] == "people/robin-hale.md"
    assert Notebook(root).list("people") == ["people/robin-hale.md", "people/sam.md"]
    assert (root / ".state/archived/people/robin.md").is_file()          # moved, never deleted
    assert read_json(state_path(root, "same-person.json"), {})["people/robin-hale.md|people/robin.md"]["same"]


def test_no_keeps_both_pages_and_the_pair_is_not_asked_again(root):
    rows = same_person.judge(root, {}, run=_answer(False, "assistant or delegate"))
    assert "kept" not in rows[0]
    assert len(Notebook(root).list("people")) == 3
    verdict = read_json(state_path(root, "same-person.json"), {})["people/robin-hale.md|people/robin.md"]
    assert (verdict["same"], verdict["address_role"]) == (False, "assistant or delegate")
    assert same_person.judge(root, {}, run=lambda *a: pytest.fail("already judged")) == []


def test_an_answer_outside_the_schema_merges_nothing(root):
    rows = same_person.judge(root, {}, run=lambda *a: {"result": json.dumps({"same": "yes"})})
    assert rows[0]["outcome"] == "failed" and "invalid answer" in rows[0]["error"]
    assert len(Notebook(root).list("people")) == 3
    assert "same" not in read_json(state_path(root, "same-person.json"), {})["people/robin-hale.md|people/robin.md"]


def test_an_answer_in_a_json_fence_is_read(root):
    """A Claude Code turn returned its JSON inside ```json ... ``` (2026-11-03 trial)."""
    answer = json.dumps({"same": False, "address_role": "unclear", "reason": "Different threads."})
    rows = same_person.judge(root, {}, run=lambda *a: {"result": f"Checked both pages.\n```json\n{answer}\n```"})
    assert rows[0]["same"] is False


def test_a_page_folded_by_one_answer_is_not_asked_about_again(root):
    """2026-11-03 trial: after the first fold, the next pair named the archived page and the run stopped."""
    _person(Notebook(root), "people/robin-h.md", "Robin H", "robin.h@mail.example")
    asked = []

    def run(workspace, prompt, config, stage):
        asked.append(prompt)
        return {"result": json.dumps({"same": True, "address_role": "their own", "reason": "Same threads."})}
    rows = same_person.judge(root, {}, run=run, limit=9)
    assert all("kept" in row for row in rows) and len(Notebook(root).list("people")) == 2


def test_a_pair_whose_judgement_fails_waits_a_day_and_the_next_pair_is_asked(root):
    """#2741: candidates come in a fixed order, so a pair that kept failing was asked
    first on every run and the pairs behind it were never judged."""
    _person(Notebook(root), "people/sam-ito-2.md", "Sam", "sam.ito@home.example")
    asked = []

    def run(workspace, prompt, config, stage):
        asked.append(prompt)
        if len(asked) == 1:
            return {"result": "not json", "usage": {"input_tokens": 7}}
        return {"result": json.dumps({"same": False, "address_role": "none shared", "reason": "Different."})}
    rows = same_person.judge(root, {}, run=run)
    assert [row.get("outcome") for row in rows] == ["failed", None]
    assert rows[0]["usage"] == {"input_tokens": 7}                       # paid for, so counted
    assert rows[0]["pages"] != rows[1]["pages"]
    # Not asked again today; tomorrow it is.
    assert rows[0]["pages"] not in [pair["pages"] for pair in same_person.candidates(root)]
    verdicts = read_json(state_path(root, "same-person.json"), {})
    key = "|".join(rows[0]["pages"])
    verdicts[key]["failed"] = "2000-01-01"
    write_json(state_path(root, "same-person.json"), verdicts)
    assert rows[0]["pages"] in [pair["pages"] for pair in same_person.candidates(root)]


@pytest.mark.parametrize("when", ["before_packet", "during_model"])
@pytest.mark.parametrize("recreated", [False, True])
def test_daily_same_person_skips_a_pair_archived_after_selection(root, monkeypatch, _claim_audit_passes, when, recreated):
    from connectonion.rem import daily, runner
    from connectonion.rem.config import set_config
    from connectonion.rem.files import maintenance_lock
    from connectonion.rem.merge import merge_into
    from connectonion.rem.service import run_logs
    set_config(root, ["runner", "claude-code"])
    monkeypatch.setattr(runner, "ready", lambda config: ("offline", ""))
    monkeypatch.setattr(daily, "unfinished_by_recency", lambda root: [])
    monkeypatch.setattr(daily.quota, "read", lambda config: {"unknown": "no meter"})
    said, calls = [], []

    def archive():
        with maintenance_lock(root):
            merge_into(Notebook(root), "people/robin-hale.md", "people/robin.md", "same person")
            if recreated:
                (root / "people/robin.md").write_text("# Robin\n\nRecreated old name.\n")

    def say(text):
        said.append(text)
        if when == "before_packet" and text.startswith("Same person?"):
            archive()

    def run_task(workspace, prompt, config, stage):
        assert stage == "same-person"
        calls.append(stage)
        archive()
        return {"result": json.dumps({"same": True, "address_role": "their own", "reason": "Same threads."}),
                "usage": {"input_tokens": 10}}

    monkeypatch.setattr(runner, "run_task", run_task)
    # Exercise the real child path; only its model boundary is replaced.
    monkeypatch.setattr(runner, "run_claim_task", _claim_audit_passes)
    result = daily.run_daily(root, maintain=lambda root: {"outcome": "no_change"}, say=say)

    assert result["outcome"] == "completed"
    assert any("Skipping same-person pair" in text and "people/robin.md" in text for text in said), (said, result)
    assert read_json(state_path(root, same_person.VERDICTS), {}) == {}
    assert len(calls) == (when == "during_model")
    run = next(record for record in run_logs(root) if record.get("phase") == "same-person")
    assert run["outcome"] == "completed"
    assert run["runner_attempts"] == (when == "during_model")
    if calls:
        assert run["usage"] == {"input_tokens": 10}


@pytest.mark.parametrize("zone, moment, day", [
    ("Pacific/Honolulu", "2026-11-06T01:00:00+00:00", "2026-11-05"),
    ("Pacific/Kiritimati", "2026-11-05T12:00:00+00:00", "2026-11-06"),
])
def test_verdict_dates_and_failed_retries_use_the_notebook_day(root, monkeypatch, zone, moment, day):
    from datetime import datetime, timedelta
    from connectonion.rem import service
    from connectonion.rem.config import set_config

    set_config(root, ["schedule.timezone", zone])
    moment = datetime.fromisoformat(moment)
    monkeypatch.setattr(service, "now", lambda: moment)
    [pair] = same_person.candidates(root)
    same_person._failed(root, pair, ValueError("fixture failure"))
    assert read_json(state_path(root, same_person.VERDICTS), {})["|".join(pair["pages"])]["failed"] == day
    assert same_person.candidates(root) == []
    moment += timedelta(days=1)
    assert same_person.candidates(root) == [pair]
    [row] = same_person.judge(root, {}, run=_answer(False))
    assert row["date"] == (datetime.fromisoformat(day) + timedelta(days=1)).date().isoformat()


def _mia_pair(root):
    """#3537's shape: an investigated page made from her address, and a chat stub with her first name."""
    notebook = Notebook(root)
    _person(notebook, "people/mia-chen.md", "Mia Chen", "mia@acme.example", "- Runs sales at Acme [1].\n")
    notebook.stub_person("people/mia.md", "Mia", ["wxid_mia01"])
    state = read_json(state_path(root, "map.json"), {})
    state["people"].append({"record": "people/mia-chen.md", "addresses": ["mia@acme.example"]})
    write_json(state_path(root, "map.json"), state)
    return notebook


def test_a_no_given_before_the_pages_shared_an_address_is_asked_again_once(root):
    """#3537: the pair was judged "not the same" while one page was a stub holding only a chat id.
    Maintenance later wrote her address onto the stub, and the old "no" kept the two pages apart
    for good. A verdict answers the evidence it was shown: a shared address is new evidence, asked
    once more; the answer to that is final."""
    notebook = _mia_pair(root)
    pair = ["people/mia-chen.md", "people/mia.md"]
    write_json(state_path(root, "same-person.json"), {"|".join(pair): {
        "why": "one name inside the other", "same": False, "address_role": "none shared",
        "reason": "The stub holds only a chat id.", "date": "2026-11-23"}})
    assert pair not in [found["pages"] for found in same_person.candidates(root)]
    stub = notebook.read("people/mia.md")
    notebook.write("people/mia.md", stub.replace("- Email: Unknown", "- Email: mia@acme.example"))
    found = next(found for found in same_person.candidates(root) if found["pages"] == pair)
    assert found["why"] == "one page lists mia@acme.example, the address the other was made from"

    def asked(workspace, prompt, config, stage):
        return {"result": json.dumps({"same": False, "address_role": "unclear", "reason": "Still unsure."})}
    rows = same_person.judge(root, {}, run=asked, limit=9)
    assert pair in [row["pages"] for row in rows]
    assert pair not in [found["pages"] for found in same_person.candidates(root)]


def test_an_address_a_folded_page_was_made_from_belongs_to_the_page_it_folded_into(root):
    """#3537: map.json still named the page her address was first mapped to; that page had been
    folded into Mia Chen's, so a stub listing her address tied to nothing and the pair was never
    found by its address."""
    notebook = _mia_pair(root)
    stub = notebook.read("people/mia.md")
    notebook.write("people/mia.md", stub.replace("- Email: Unknown", "- Email: mia@acme.example"))
    write_json(state_path(root, "map.json"), {"people": [
        {"record": "people/mia-old.md", "addresses": ["mia@acme.example"]}]})
    write_json(state_path(root, "aliases.json"), {"people/mia-old.md": {"into": "people/mia-chen.md"}})
    found = next(found for found in same_person.candidates(root)
                 if found["pages"] == ["people/mia-chen.md", "people/mia.md"])
    assert found["why"] == "one page lists mia@acme.example, the address the other was made from"


def test_one_name_one_organisation_and_one_last_contact_on_two_pages_is_proposed(root):
    """#3537's acceptance shape: two pages with the same title, the same company and the same last
    contact are put to the judge; nothing about them is decided by code alone."""
    notebook = Notebook(root)
    for record in ("people/mia-chen.md", "people/mia-chen-2.md"):
        notebook.stub_person(record, "Mia Chen", [], company="Acme", last_contact="2026-11-22")
    found = next(found for found in same_person.candidates(root)
                 if found["pages"] == ["people/mia-chen-2.md", "people/mia-chen.md"])
    assert found["why"] == "same name: mia chen"


def test_same_person_gets_only_authorized_wechat_counterpart_originals(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from connectonion.rem import chat, service

    book = Notebook(tmp_path)
    wechat, mail = "people/wechat.md", "people/mail.md"
    book.stub_person(wechat, "Robin Test", ["wxid_robin"])
    _person(book, mail, "Robin Test", "robin@example.test")
    now = datetime.now(timezone.utc)
    source = {"kind": "wechat", "enabled": True, "consented": True, "chats": ["*", "fixture@chatroom"],
              "since": (now - timedelta(days=2)).isoformat()}
    monkeypatch.setattr(service, "subscriptions", lambda root: {"wechat": source})
    def message(n, correspondent, sender, text):
        return {"id": str(n), "chat": correspondent, "kind": "text", "sender": sender, "at": now.isoformat(), "text": text}
    other = [message(1, "wxid_robin", "wxid_robin", "My email is robin@example.test."),
             message(2, "wxid_other", "wxid_other", "Unrelated private message."),
             message(3, "fixture@chatroom", "wxid_robin", "Group private message.")]
    owner = [message(4, "wxid_robin", "wxid_owner", "Owner-only text.")]
    monkeypatch.setattr(chat, "_wechat_streams", lambda: (("other", other), ("user", owner)))
    pair = {"pages": [mail, wechat], "why": "same name"}
    directory = tmp_path / "packet"
    directory.mkdir()
    task = same_person.prepare(tmp_path, pair, directory=directory)
    packet = (directory / "material.md").read_text()
    assert "My email is robin@example.test." in packet
    assert all(text not in packet for text in ("Unrelated private message.", "Group private message.", "Owner-only text."))
    [short_id] = task["wechat_sources"]
    assert chat.WECHAT_CITATION.fullmatch(short_id)

    answer = {"same": True, "address_role": "verified through WeChat",
              "reason": "The contact gives the other page's email as their own.", "wechat_sources": [short_id]}
    from connectonion.rem.runner import RunFailed
    for invented in ([], ["wechat:deadbeef0000"]):
        with pytest.raises(RunFailed, match="short evidence IDs"):
            same_person.check(task, {"result": json.dumps({**answer, "wechat_sources": invented})})
    assert not read_json(state_path(tmp_path, same_person.VERDICTS), {})
    source["consented"] = False
    with pytest.raises(RunFailed, match="approval changed"):
        same_person.check(task, {"result": json.dumps(answer)})
    source["consented"] = True
    source["since"] = (now + timedelta(seconds=1)).isoformat()
    with pytest.raises(RunFailed, match="approval changed"):
        same_person.check(task, {"result": json.dumps(answer)})
    # The ordinary rolling default changes on every read; all supplied evidence
    # is still inside the effective window so the decision is valid.
    source["since"] = (now - timedelta(days=2) + timedelta(seconds=1)).isoformat()
    merged = same_person.check(task, {"result": json.dumps(answer)})
    assert merged["same"] and len(book.list("people")) == 1


def test_chat_activity_can_reopen_an_older_name_only_no(tmp_path):
    from datetime import datetime, timezone
    from connectonion.rem import onboard

    a, b = "people/a.md", "people/b.md"
    book = Notebook(tmp_path)
    book.stub_person(a, "Robin Test", ["wxid_robin"])
    book.stub_person(b, "Robin Test", [])
    key = a + "|" + b
    write_json(state_path(tmp_path, same_person.VERDICTS), {key: {"same": False, "why": "same name: robin test"}})
    now = datetime.now(timezone.utc)
    write_json(state_path(tmp_path, "subscriptions.json"), {"wechat": {
        "kind": "wechat", "enabled": True, "consented": True, "chats": ["wxid_robin"], "since": ""}})
    onboard.record_activity(tmp_path, [{"address": "wxid_robin", "last": now.isoformat(), "sent": 0, "received": 2}])
    [pair] = same_person.candidates(tmp_path)
    assert pair["pages"] == [a, b]
    write_json(state_path(tmp_path, same_person.VERDICTS), {key: {**pair, "same": False}})
    assert not same_person.candidates(tmp_path)


def test_unavailable_wechat_does_not_spend_the_identity_ready_checkpoint(tmp_path, monkeypatch):
    from datetime import datetime, timezone

    from connectonion.rem import chat, service
    from connectonion.useful_tools import bounded_fs

    book = Notebook(tmp_path)
    a, b = "people/a.md", "people/b.md"
    book.stub_person(a, "Robin Test", ["wxid_robin"])
    book.stub_person(b, "Robin Test", [])
    now = datetime.now(timezone.utc)
    sub = {"enabled": True, "consented": True, "chats": ["*"], "since": ""}
    monkeypatch.setattr(service, "subscriptions", lambda root: {"wechat": sub})
    def blocked(*args, **kwargs):
        raise bounded_fs.BoundedTimeout("fixture archive not responding")
    monkeypatch.setattr(chat, "wechat_window", blocked)
    directory = tmp_path / "packet"
    directory.mkdir()
    pair = {"pages": [a, b], "why": "same name", "wechat_at": now.isoformat()}
    task = same_person.prepare(tmp_path, pair, directory=directory)
    assert task["wechat_sources"] == []
    assert "WeChat archive could not be read" in (directory / "material.md").read_text()
    output = {"result": json.dumps({"same": False, "address_role": "unclear", "reason": "Missing evidence."})}
    result = same_person.check(task, output)
    assert "wechat_at" not in result
    assert result["wechat_attempted_on"] == result["date"]
    assert not same_person._due(tmp_path, result, "same name", pair["wechat_at"])
    assert same_person._due(tmp_path, {**result, "wechat_attempted_on": "2000-01-01"}, "same name", pair["wechat_at"])
    assert not same_person._due(tmp_path, {"same": False, "address_role": "assistant or delegate"},
                                "same name", pair["wechat_at"])
