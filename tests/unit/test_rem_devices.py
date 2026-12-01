"""This machine's own device page (#3506): evidence only, one page per machine, owner-private."""

import json
import re

from typer.testing import CliRunner

from connectonion.rem import store
from connectonion.rem.config import prepare
from connectonion.rem.devices import map_this_device
from connectonion.rem.files import Notebook
from connectonion.rem.reader import TEMPLATE, snapshot
from tests.unit.test_rem_reader import _run_reader_js

ADDRESS = "0x" + "ab" * 32


def _facts(root, **change):
    facts = {"host": "studio-mac", "address": ADDRESS, "identity": "/home/owner/.co",
             "platform": "Darwin 25.6.0 (arm64)", "kind": "laptop", "kind_source": "pmset reports an internal battery",
             "root": str(root), "version": "9.9.9", "today": "2026-11-29"}
    return {**facts, **change}


def _book(tmp_path):
    root = tmp_path / "rem"
    prepare(root)
    return Notebook(root)


def _rail_shows_devices(root) -> bool:
    """The reader's own rail rule (RAIL_FILLED / railHas) over the reader's own snapshot of this notebook."""
    text = TEMPLATE.read_text()
    pick = lambda pattern: re.search(pattern, text, re.S).group(0)  # noqa: E731
    script = "\n".join([
        "const REM = " + json.dumps(snapshot(root, local=True)) + ";", "let detailReady = true;",
        pick(r"const ACTIVITY = [^\n]*"), pick(r"function memoryCategories\(\)[^\n]*"),
        pick(r"function listedRecords\(\)[^\n]*"), pick(r"function inCategory\([^\n]*"),
        pick(r"const RAIL_FILLED = [^\n]*"), pick(r"function railHas\(.*?\n\}"),
        "console.log(JSON.stringify({devices: railHas('devices'), people: railHas('people')}));"])
    return _run_reader_js(script)["devices"]


def test_no_source_naming_the_device_means_no_page_and_the_rail_stays_hidden(tmp_path):
    book = _book(tmp_path)
    assert map_this_device(book, _facts(book.root, host="", address="")) == {"record": "", "written": False}
    assert book.list("devices") == []
    assert _rail_shows_devices(book.root) is False


def test_one_source_makes_one_page_citing_it(tmp_path):
    book = _book(tmp_path)
    result = map_this_device(book, _facts(book.root, address="", kind="", identity="/home/owner/.co"))
    assert result["written"] and book.list("devices") == [result["record"]] == ["devices/studio-mac.md"]
    page = book.read(result["record"])
    assert "- Host: studio-mac [1]" in page
    assert "- [1] hostname — socket.gethostname() on this machine returned studio-mac" in page
    # What nothing proved says so, never a guess.
    assert "- Address: Unknown (no agent identity in /home/owner/.co; run co init)" in page
    assert "- Kind: Unknown (" in page and "- Location: Unknown (" in page
    assert "[2] identity" not in page and "[6] kind" not in page


def test_page_carries_every_field_and_section_the_reader_renders(tmp_path):
    book = _book(tmp_path)
    page = book.read(map_this_device(book, _facts(book.root))["record"])
    facts = store.parse_facts(page)
    for label in ("Kind", "Host", "Location", "Role", "Status", "Last activity"):
        assert f"- {label}: " in page
    assert facts["Kind"] == "laptop" and facts["Status"] == "active" and facts["Role"] == "owner"
    assert f"- Address: {ADDRESS} [2]" in page and "keys/agent.key" in page
    for section in ("What it is", "What it reads", "What may flow to it", "Last activity", "Sources"):
        assert f"\n## {section}\n" in page


def test_the_machines_own_page_written_twice_is_one_page(tmp_path):
    book = _book(tmp_path)
    first = map_this_device(book, _facts(book.root))
    again = map_this_device(book, _facts(book.root))
    renamed = map_this_device(book, _facts(book.root, host="renamed-mac", today="2026-11-30"))
    assert first["written"] and not again["written"]
    assert first["record"] == again["record"] == renamed["record"]
    assert book.list("devices") == [first["record"]]
    assert "- Host: renamed-mac [1]" in book.read(first["record"])


def test_a_revoked_device_keeps_its_page_and_status(tmp_path):
    book = _book(tmp_path)
    record = map_this_device(book, _facts(book.root))["record"]
    book.write(record, book.read(record).replace("- Status: active [5]", "- Status: revoked [5]"))
    map_this_device(book, _facts(book.root, today="2026-12-01"))
    assert book.list("devices") == [record]
    assert "- Status: revoked [5]" in book.read(record)


def test_device_page_is_owner_private_and_holds_no_secret(tmp_path):
    book = _book(tmp_path)
    record = map_this_device(book, _facts(book.root))["record"]
    store.refresh(book.root)
    assert store.get_record(book.root, record, privacy="cover")["record"] == record
    assert store.get_record(book.root, record, privacy="public") is None
    assert store.query_records(book.root, category="devices", privacy="public", include_unlisted=True)["total"] == 0
    assert not any(r["path"] == record for r in snapshot(book.root, public_only=True)["records"])
    page = book.read(record)
    assert not re.search(r"seed|recovery|signing|private key|password|token", page, re.I)


def test_real_identity_gives_the_public_address_only(tmp_path, monkeypatch):
    from connectonion import address
    co_dir = tmp_path / "co"
    identity = address.generate()
    address.save(identity, co_dir)
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(co_dir))
    book = _book(tmp_path)
    page = book.read(map_this_device(book)["record"])
    assert f"- Address: {identity['address']} [2]" in page
    assert identity["seed_phrase"] not in page
    assert bytes(identity["signing_key"]).hex() not in page


def test_reader_shows_devices_once_a_page_exists(tmp_path):
    book = _book(tmp_path)
    assert _rail_shows_devices(book.root) is False
    map_this_device(book, _facts(book.root))
    assert _rail_shows_devices(book.root) is True


def test_map_devices_command_writes_this_machines_page(tmp_path):
    from connectonion.cli.main import app
    root = tmp_path / "rem"
    prepare(root)
    runner = CliRunner()
    first = runner.invoke(app, ["rem", "--root", str(root), "map", "devices"])
    assert first.exit_code == 0, first.output
    again = runner.invoke(app, ["rem", "--root", str(root), "map", "devices"])
    assert again.exit_code == 0 and "already up to date" in again.output
    assert len(Notebook(root).list("devices")) == 1
    refused = runner.invoke(app, ["rem", "--root", str(root), "map", "devices", "--source", "gmail"])
    assert refused.exit_code != 0


def test_the_map_init_runs_writes_this_machines_page_once(tmp_path):
    from connectonion.rem.map import build_map
    book = _book(tmp_path)
    first = build_map(book.root, {}, {}, skill_directories=[])
    build_map(book.root, {}, {}, skill_directories=[])
    assert [row["record"] for row in first["devices"]] == book.list("devices")
    assert len(book.list("devices")) == 1


def test_the_page_and_the_policy_file_name_this_machine_the_same_way(tmp_path, monkeypatch):
    """#3542 wrote `devices/<host>.policy.md`; this page was `devices/<host.local>-<address>.md`, so the Devices list
    drew one machine twice: a page with no policy, and a policy with no page."""
    from connectonion.rem import policy_own, policy_view
    monkeypatch.setattr(policy_own.socket, "gethostname", lambda: "Studio-Mac.local")
    book = _book(tmp_path)
    record = map_this_device(book, _facts(book.root, host="Studio-Mac.local"))["record"]
    assert record == policy_own.this_device() + ".md" == "devices/studio-mac.md"
    policy_own.ensure(book.root, servers_file=tmp_path / "none.yaml")
    assert policy_view.stubs(book.root, {record}) == [stub for stub in policy_view.stubs(book.root, {record})
                                                      if stub["category"] != "devices"]  # no second, page-less device
    assert "Its policy decides" in book.read(record) and "No flow policy yet" not in book.read(record)
