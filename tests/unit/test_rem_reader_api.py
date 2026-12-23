"""Native clients use the same data as the browser, without executing returned HTML."""

import json

import pytest
from test_rem_live_reader import call
from test_rem_oip import request

from connectonion.rem import reader
from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook
from connectonion.rem.live_host import reader_token


@pytest.fixture
def owner(tmp_path, monkeypatch):
    monkeypatch.setenv("CONNECTONION_REM_CACHE", str(tmp_path / "cache"))
    root = tmp_path / "rem"
    prepare(root)
    book = Notebook(root)
    book.write("people/ada.md", "# Ada Finch\n\n## Notes\nOrchard review.\nHiddenMarker [sensitive]\n")
    book.write("projects/orchard.md", "# Orchard\n\n## Notes\nReplant.\n")
    assert reader.refresh(root, ("full", "remote"))
    return root


def get(root, resource, query=b"", **kwargs):
    routes = {"rem_root": root, "identity_dir": root.parent}
    kwargs.setdefault("cookie", "co_rem=" + reader_token(root.parent))
    return call(routes, "GET", "/rem/api/v1/" + resource, query=query, **kwargs)


def ask(root, resource, **params):
    return request(root, op="reader", version=1, resource=resource, params=params)


def test_contract_and_identity(owner):
    status, headers, body = get(owner, "openapi.json")
    assert status == 200 and "no-store" in headers["cache-control"]
    paths = json.loads(body)["paths"]
    assert "/rem/api/v1/today" in paths
    assert get(owner, "today", cookie="")[0] == 401
    assert get(owner, "today", client="192.0.2.1")[0] == 404
    assert not request(owner, address="visitor", op="reader", version=1, resource="today")["ok"]
    assert not request(owner, authenticated=False, op="reader", version=1, resource="today")["ok"]


def test_views_are_json(owner):
    for name in (
        "capabilities",
        "shell",
        "details",
        "today",
        "bots",
        "memory",
        "projects",
        "graph",
        "changes",
        "agenda",
        "settings",
    ):
        status, _, body = get(owner, name)
        assert status == 200, name
        response = ask(owner, name)
        assert response["ok"], response
        assert "html" not in response and "HiddenMarker" not in json.dumps(response)
        expected = set(json.loads(body))
        if name == "settings":
            expected.add("devices")
        if name == "shell":
            expected -= {"root", "root_display"}
            assert str(owner) not in json.dumps(response)
        assert response["result"].keys() == expected, name
    assert "today_queue" in ask(owner, "today")["result"]
    assert ask(owner, "memory")["result"]["counts"]["projects"] == 1
    assert ask(owner, "projects")["result"]["items"][0]["path"] == "projects/orchard.md"
    assert "Replant." not in json.dumps(ask(owner, "details"))


def test_page_search_and_staleness(owner):
    page = "people/ada.md"
    local = json.loads(get(owner, "page", b"record=people/ada.md")[2])
    assert "HiddenMarker" in local["record"]["text"]
    found = ask(owner, "search", query="Orchard", limit=1)["result"]
    assert found["total"] == 2 and len(found["items"]) == 1
    result = ask(owner, "page", record=page, generation=found["generation"])["result"]
    assert "Orchard" in result["record"]["text"] and "HiddenMarker" not in str(result)
    assert ask(owner, "page", record=page, generation="stale")["code"] == "stale"
    assert get(owner, "page", b"record=missing")[0] == 404
    assert get(owner, "source", b"record=people/ada.md&id=unrelated")[0] == 404


def test_validation_and_no_write_routes(owner):
    for query in (b"limit=0", b"offset=-1", b"limit=3&limit=4", b"query=x&op=other", b"privacy=all"):
        assert get(owner, "projects", query)[0] == 400
    assert get(owner, "direct-send")[0] == 404
    assert not ask(owner, "today", local=True)["ok"]
    assert not ask(owner, "page", record="../secrets")["ok"]
    assert not request(owner, op="reader", version=9, resource="today")["ok"]


def test_remote_never_uses_local_generation(owner, monkeypatch):
    started = []
    monkeypatch.setattr(reader, "_spawn_refresh", lambda *args, **kwargs: started.extend(args[1]))
    Notebook(owner).write("projects/fresh.md", "# Fresh\n\nOnly local.")
    assert reader.refresh(owner, ("full",))
    result = ask(owner, "shell")
    assert result["code"] == "preparing" and "result" not in result
    assert started == ["remote"]


def test_pagination_validation_and_relay_size(owner, monkeypatch):
    from connectonion.network.host.ws_router import rem

    assert get(owner, "records", b"category=projects&offset=1")[0] == 200
    assert ask(owner, "records", category="projects", offset=1)["result"]["items"] == []
    assert ask(owner, "records", limit=-1)["code"] == "invalid"
    assert ask(owner, "search", query="   ")["code"] == "invalid"
    monkeypatch.setattr(rem, "MAX_WIKI_BYTES", 10)
    assert ask(owner, "shell")["code"] == "size"


@pytest.mark.parametrize("remote", [False, True])
@pytest.mark.parametrize("broken", ["absent", "corrupt"])
def test_missing_data_is_republished(owner, monkeypatch, remote, broken):
    name = "remote-data.json" if remote else "data.json"
    path = reader._cache_dir() / reader._manifest(owner)["files"][name]
    if broken == "absent":
        path.unlink()
    else:
        path.write_text("invalid")
    monkeypatch.setattr(reader, "_spawn_refresh", reader.refresh)
    if remote:
        assert ask(owner, "memory")["code"] == "preparing"
        assert ask(owner, "memory")["ok"]
    else:
        assert get(owner, "memory")[0] == 503
        assert get(owner, "memory")[0] == 200


def test_external_edit_schedules_walk(owner, monkeypatch):
    previous = ask(owner, "memory")["result"]["generation"]
    path = owner / "people" / "ada.md"
    path.write_text("# Ada Finch\n\nChanged by another tool.")
    now = reader._now()
    monkeypatch.setattr(reader, "_now", lambda: now + reader.REBUILD_INTERVAL + 2)
    monkeypatch.setattr(reader, "_spawn_refresh", reader.refresh)
    assert ask(owner, "inbox", known=previous)["result"]["refresh_pending"]
    assert "refresh_pending" not in ask(owner, "inbox")["result"]
    assert ask(owner, "page", record="people/ada.md", generation=previous)["code"] == "stale"
    assert "Changed by another tool" in ask(owner, "page", record="people/ada.md")["result"]["record"]["text"]


def test_only_cited_sources_are_returned():
    from connectonion.rem.reader_api import APIError, Source, _page

    data = {
        "records": [{"path": "a", "text": "- [1] gmail:demo1\n"}, {"path": "b", "text": ""}],
        "source_context": {"gmail:demo1": {"excerpt": "Synthetic"}},
    }
    assert _page(data, Source(record="a", id="gmail:demo1"))["context"]["excerpt"] == "Synthetic"
    with pytest.raises(APIError, match="unavailable"):
        _page(data, Source(record="b", id="gmail:demo1"))


def test_schema_and_method_errors(owner):
    paths = json.loads(get(owner, "openapi.json")[2])["paths"]
    for name in ("page", "source", "search", "today", "memory", "bots"):
        responses = paths["/rem/api/v1/" + name]["get"]["responses"]
        schema = responses["200"]["content"]["application/json"]["schema"]
        assert "generation" in schema["required"] and "as_of" in schema["required"]
        assert "code" in responses["400"]["content"]["application/json"]["schema"]["required"]
    status, headers, body = get(owner, "memory", cookie="")
    assert status == 401 and headers["content-type"].startswith("application/json")
    assert json.loads(body)["code"] == "unauthorized"
    status, _, body = call(
        {"rem_root": owner, "identity_dir": owner.parent},
        "POST",
        "/rem/api/v1/bots",
        cookie="co_rem=" + reader_token(owner.parent),
    )
    assert status == 405 and json.loads(body)["code"] == "method"


def test_inbox_is_bounded_and_conditional(owner):
    response = ask(owner, "inbox")
    assert response["ok"]
    inbox = response["result"]
    assert inbox["mobile_inbox"] and inbox["records"] == []
    assert "graph" not in inbox and "reviews" not in inbox and "root" not in inbox
    assert "Replant" not in json.dumps(inbox)
    generation = inbox["generation"]
    assert ask(owner, "inbox", known=generation)["result"] == {
        "unchanged": True, "generation": generation, "as_of": inbox["as_of"]
    }
    assert not request(owner, address="visitor", op="reader", version=1, resource="inbox")["ok"]
    for view in ("queue", "directory", "bot_list", "project_list", "brief"):
        assert ask(owner, view, generation="stale")["code"] == "stale"
        assert ask(owner, view, generation=generation)["ok"]
    assert "Replant" not in json.dumps(ask(owner, "directory"))


def test_inbox_excludes_closed_and_unrelated_records():
    from connectonion.rem.reader_api import _inbox

    person = {"path": "people/one.md", "category": "people", "title": "One", "text": "Private body"}
    data = {
        "records": [person, {**person, "path": "people/two.md"}],
        "today_queue": [{"bucket": "mine", "record": person["path"], "closed": False, "text": "Reply"}] * 40
    }
    result = _inbox(data)
    assert len(result["today_queue"]) == 24 and result["queue_more"]
    assert [r["path"] for r in result["records"]] == [person["path"]]
    assert "Private body" not in json.dumps(result)


def test_inbox_uses_recent_remote_publication_during_refresh(owner, monkeypatch):
    first = ask(owner, "inbox")["result"]
    started = []
    monkeypatch.setattr(reader, "_spawn_refresh", lambda *args, **kw: started.extend(args[1]))
    Notebook(owner).write("projects/pending.md", "# Pending\n\nNot published.")
    assert ask(owner, "inbox", known=first["generation"])["result"]["unchanged"]
    assert started == ["remote"]
    assert "pending.md" not in json.dumps(ask(owner, "directory", generation=first["generation"]))
    now = reader._now()
    monkeypatch.setattr(reader, "_now", lambda: now + 901)
    assert ask(owner, "inbox")["code"] == "preparing"


def test_relay_supports_macos_socks_proxy():
    import tomllib
    from pathlib import Path

    project = tomllib.loads((Path(__file__).resolve().parents[2] / "pyproject.toml").read_text())
    assert any(dep.startswith("python-socks[asyncio]") for dep in project["project"]["dependencies"])


def test_inbox_owner_stub_without_directory():
    from connectonion.rem.reader_api import _inbox

    me = {"path": "people/me.md", "category": "people", "title": "A Finch", "text": "Never include"}
    data = {"records": [me, {**me, "path": "people/other.md"}], "owner": me["path"]}
    rows = _inbox(data)["records"]
    assert len(rows) == 1 and rows[0]["title"] == me["title"] and rows[0]["text"] == ""
    assert _inbox(dict(data, shared=True))["records"] == []


def test_live_actions_are_advertised_on_both_owner_transports(owner):
    status, _, data = get(owner, "todo")
    assert status == 200
    actions = json.loads(data)["actions"]
    assert set(actions) == {"compose", "create", "finish", "followup", "reopen", "review", "transcribe"}
    assert ask(owner, "todo")["result"]["actions"] == actions
    assert get(owner, "todo", cookie="")[0] == 401
    assert not request(owner, address="visitor", op="reader", version=1, resource="todo")["ok"]


def test_local_inbox_during_rebuild(owner, monkeypatch):
    started = []
    monkeypatch.setattr(reader, "_spawn_refresh", lambda *args, **kwargs: started.extend(args[1]))
    _, _, body = get(owner, "inbox")
    generation = json.loads(body)["generation"]
    Notebook(owner).write("projects/fresh.md", "# Fresh\n\nOnly local.")
    status, _, body = get(owner, "inbox")
    assert status == 200 and json.loads(body)["generation"] == generation
    assert started == ["full"]
    assert get(owner, "inbox", f"known={generation}".encode())[0] == 200
    assert get(owner, "directory", f"generation={generation}".encode())[0] == 200
    assert get(owner, "directory", b"generation=old")[0] == 409
    assert get(owner, "directory")[0] == 503
    assert get(owner, "inbox", cookie="")[0] == 401
    built = reader._manifest(owner)["rows"]["full"]["built_at"]
    for age in (-1, 900):
        monkeypatch.setattr(reader, "_now", lambda: built + age)
        assert get(owner, "inbox")[0] == 503


@pytest.mark.parametrize("remote", [False, True])
def test_pending_inbox_revalidates_after_publish(owner, monkeypatch, remote):
    def inbox(**params):
        if remote:
            return ask(owner, "inbox", **params)["result"]
        query = ("known=" + params["known"]).encode() if params else b""
        return json.loads(get(owner, "inbox", query)[2])

    monkeypatch.setattr(reader, "_spawn_refresh", lambda *args, **kwargs: True)
    first = inbox()
    assert "refresh_pending" not in first
    Notebook(owner).write("projects/new.md", "# Fresh\n\nNew task.\n")
    assert inbox()["refresh_pending"] is True
    same = inbox(known=first["generation"])
    assert same["unchanged"] and same["refresh_pending"]
    assert "records" not in same
    assert reader.refresh(owner, ("remote" if remote else "full",))
    fresh = inbox(known=first["generation"])
    assert fresh["generation"] != first["generation"]
    assert "refresh_pending" not in fresh
    assert "refresh_pending" not in inbox(known=fresh["generation"])
    schema = json.loads(get(owner, "openapi.json")[2])
    response = schema["paths"]["/rem/api/v1/inbox"]["get"]["responses"]["200"]
    variants = response["content"]["application/json"]["schema"]["oneOf"]
    assert all("refresh_pending" in item["properties"] and "refresh_pending" not in item["required"]
               for item in variants)


def test_first_inbox_includes_only_complete_small_calendar():
    from connectonion.rem import reader_api as api

    full = {"records": [], "today_queue": [], "calendar": {"events": [{"title": "Review"}]}, "todos": None}
    initial = api._section(full, "inbox", api.Inbox())
    assert initial["initial_agenda"] == api._project(full, "agenda", api.View())
    assert "initial_agenda" not in api._section(full, "inbox", api.Inbox(known="previous"))
    assert "initial_agenda" not in api._section(dict(full, shared=True), "inbox", api.Inbox())
    full["calendar"]["events"][0]["title"] = "会" * 5000
    assert "initial_agenda" not in api._section(full, "inbox", api.Inbox())


def test_first_agenda_matches_the_authorized_publication(owner, monkeypatch):
    from connectonion.rem import reader_api as api

    def snapshot(root, remote, expected, *, inbox=False):
        event = {"title": "Remote" if remote else "Only on this Mac"}
        data = {"records": [], "today_queue": [], "as_of": "today",
                "calendar": {"events": [event]}, "todos": {"items": []}}
        return data, "current", False

    monkeypatch.setattr(api, "_snapshot", snapshot)
    first = ask(owner, "inbox")["result"]
    agenda = ask(owner, "agenda", generation=first["generation"])["result"]
    assert first["initial_agenda"] == {key: agenda[key] for key in ("calendar", "todos")}
    assert "Only on this Mac" not in json.dumps(first)
    assert "initial_agenda" not in ask(owner, "inbox", known="previous")["result"]
    assert "initial_agenda" not in ask(owner, "inbox", known="current")["result"]
    assert not request(owner, address="visitor", op="reader", version=1, resource="inbox")["ok"]


def test_first_agenda_budget_counts_both_fields_in_utf8_bytes():
    from connectonion.rem import reader_api as api

    full = {"records": [], "calendar": {"events": []}, "todos": {"note": "会"}}
    agenda = api._project(full, "agenda", api.View())
    used = len(json.dumps(agenda, ensure_ascii=False, separators=(",", ":")).encode())
    full["todos"]["note"] += "x" * (12 * 1024 - used)
    assert "initial_agenda" in api._section(full, "inbox", api.Inbox())
    full["todos"]["note"] += "x"
    assert "initial_agenda" not in api._section(full, "inbox", api.Inbox())


def test_settings_owner_device_summary_excludes_discovered_servers(owner, monkeypatch):
    from connectonion.rem import policy_own, reader_api
    from connectonion.network.trust import nodes

    monkeypatch.setattr(policy_own, "_host", lambda: "Studio MacBook")
    policy_own.ensure_this_device(owner, policy_own.this_device(), "Studio MacBook")
    nodes.ensure(owner, "devices/mini", {"kind": "device", "name": "Home mini",
                                       "reach": ["not for display"], "edges": [policy_own.OWNED]})
    nodes.ensure(owner, "devices/unconfirmed", {"kind": "device", "name": "Unverified"})
    assert reader.refresh(owner, ("full", "remote"))
    assert ask(owner, "settings")["result"]["devices"] == {"primary": "Studio MacBook", "others": ["Home mini"]}
    assert "devices" not in reader_api.read(owner, "settings", {}, remote=True)
    assert not request(owner, address="visitor", op="reader", version=1, resource="settings")["ok"]
    (owner / "devices" / ("invalid" + nodes.SUFFIX)).write_text("---\nname: [\n---\n")
    assert policy_own.owner_devices(owner) is None
    (owner / "devices" / ("invalid" + nodes.SUFFIX)).unlink()
    (owner / "devices" / ("mini" + nodes.SUFFIX)).unlink()
    assert policy_own.owner_devices(owner)["others"] == []


def test_device_metadata_failure_does_not_break_settings(owner, monkeypatch):
    from connectonion.rem import policy_own

    def unavailable(root):
        raise OSError("private location")

    monkeypatch.setattr(policy_own, "owner_devices", unavailable)
    response = ask(owner, "settings")
    assert response["ok"] and response["result"]["devices"] is None
    assert "private location" not in json.dumps(response)


def test_budget_miss_uses_only_visible_citations(tmp_path, monkeypatch):
    from connectonion.rem import reader_api, reader_model

    calls = []

    def resolve(root, records, *, budget, private):
        calls.append((reader_model._source_ids(records), private))
        return {"gmail:demo": {"excerpt": "mail"}}

    monkeypatch.setattr(reader_model, "cited_context", resolve)
    full = {"shared": False, "public_threads_only": True, "as_of": "now", "records": [
        {"path": "a", "category": "people", "written": False,
         "text": "- [1] gmail:demo\n- [2] wechat:private\n- [3] outlook:saved\n"}],
        "source_context": {"outlook:saved": {"excerpt": "snapshot"}}}
    monkeypatch.setattr(reader_api, "_snapshot", lambda *args, **kwargs: (full, "g", False))
    monkeypatch.setattr("connectonion.rem.todo.tasks_about", lambda *args: [])
    full["page_mail"] = reader._remote_page_mail(tmp_path, full)
    full["page_mail"]["gmail:unrelated"] = {"excerpt": "another page"}
    page = reader_api.read(tmp_path, "page", {"record": "a"}, remote=True)
    assert "gmail:unrelated" not in page["source_context"]
    assert calls == [({"gmail:demo"}, False)]
    assert page["source_context"]["gmail:demo"]["excerpt"] == "mail"
    assert page["source_context"]["outlook:saved"]["excerpt"] == "snapshot"
    assert "gmail:demo" not in full["source_context"]
    calls.clear()
    with pytest.raises(reader_api.APIError):
        reader_api.read(tmp_path, "source", {"record": "a", "id": "gmail:unrelated"}, remote=True)
    assert not calls
    full["shared"] = True
    assert "gmail:demo" not in reader_api.read(tmp_path, "page", {"record": "a"}, remote=True)["source_context"]
    assert not calls


def test_mail_reserve_never_enters_other_resources(tmp_path, monkeypatch):
    from connectonion.rem import reader_api

    full = {"as_of": "now", "page_mail": {"gmail:a": {"excerpt": "private to page"}}}
    monkeypatch.setattr(reader_api, "_snapshot", lambda *args, **kwargs: (full, "g", False))
    monkeypatch.setattr(reader_api, "_project", lambda data, *args: data)
    assert "page_mail" not in reader_api.read(tmp_path, "details", {}, remote=True)
    assert "page_mail" in full
