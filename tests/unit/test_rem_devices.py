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
    """The reader's own rail rule (railHas) over the reader's own snapshot of this notebook: since #3669 a device
    is one of the things that make the Bots place show."""
    text = TEMPLATE.read_text()
    pick = lambda pattern: re.search(pattern, text, re.S).group(0)  # noqa: E731
    script = "\n".join([
        "const REM = " + json.dumps(snapshot(root, local=True)) + ";", "let detailReady = true;",
        pick(r"const ACTIVITY = [^\n]*"), pick(r"function memoryCategories\(\)[^\n]*"),
        pick(r"function listedRecords\(\)[^\n]*"), pick(r"function inCategory\([^\n]*"),
        pick(r"const BOT_CATEGORIES = [^\n]*"), pick(r"function railHas\(.*?\n\}"), "const threadEntries = () => [];",
        "console.log(JSON.stringify({devices: railHas('bots', ''), people: railHas('memory', '')}));"])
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


def _ssh(home, config="", known=""):
    ssh = home / ".ssh"
    ssh.mkdir(exist_ok=True)
    (ssh / "config").write_text(config)
    (ssh / "known_hosts").write_text(known)
    return ssh


def test_ordinary_ssh_map_preview_write_and_policy(tmp_path, monkeypatch):
    from pathlib import Path
    from connectonion.cli.main import app
    from connectonion.network.trust import flow, nodes
    from connectonion.rem import devices, policy_view

    book = _book(tmp_path)
    monkeypatch.setattr(devices, "local_facts", _facts)
    ssh = _ssh(Path.home(), "Include config.d/*.conf\nHost * !mbp16\n    User private-user\n",
               "parrot.local ssh-ed25519 FAKEKEY_PAYLOAD\n"
               "desk.example,Desk.Example ssh-ed25519 FAKEKEY_PAYLOAD\n"
               "studio-mac ssh-ed25519 FAKEKEY_PAYLOAD\n"
               "|1|hash|hash ssh-ed25519 FAKEKEY_PAYLOAD\n"
               "*.pattern,!negated ssh-ed25519 FAKEKEY_PAYLOAD\n"
               "@revoked revoked.local ssh-ed25519 FAKEKEY_PAYLOAD\n"
               "@cert-authority ca.local ssh-ed25519 FAKEKEY_PAYLOAD\n")
    (ssh / "config.d").mkdir()
    (ssh / "config.d" / "laptop.conf").write_text(
        "Host mbp16 desktop-two\n HostName desk.example\n IdentityFile ignored-credential-path\n")
    invoke = lambda *args: CliRunner().invoke(app, ["rem", "--root", str(book.root), *args])

    preview = invoke("--json", "map", "devices", "--dry-run")
    assert preview.exit_code == 0, preview.output
    planned = json.loads(preview.output)["data"]
    assert planned["dry_run"] and not planned["written"]
    expected = {"devices/studio-mac.md", "devices/mbp16.md", "devices/parrot-local.md"}
    assert {row["record"] for row in planned["devices"] if row["written"] and row["policy_written"]} == expected
    assert book.list("devices") == [] and nodes.load(book.root) == []

    before = flow.should_flow(book.root, [{"title": "budget", "level": "personal"}],
                              ["devices/mbp16"], "ssh", judge=lambda brief: True)
    written = invoke("map", "devices")
    assert written.exit_code == 0, written.output
    assert "devices/mbp16.md: written (ssh)" in written.output
    assert "devices/parrot-local.md: written (ssh)" in written.output
    assert set(book.list("devices")) == expected
    page = book.read("devices/mbp16.md")
    assert "mbp16, desktop-two" in page and "named entry for desk.example" in page
    assert "named entry for parrot.local" in book.read("devices/parrot-local.md")
    assert all(item not in page + preview.output + written.output for item in
               ["private-user", "FAKEKEY_PAYLOAD", "ignored-credential-path", "revoked.local", "ca.local"])

    policies = policy_view.policies(book.root)
    policy = policies["devices/mbp16.md"]
    assert policy["unclaimed"] and not policy["edges"] and not policy["open"] and "reach" not in policy
    assert policy_view.stubs(book.root, expected) == []
    assert not (expected & {row["path"] for row in snapshot(book.root, public_only=True)["records"]})
    after = flow.should_flow(book.root, [{"title": "budget", "level": "personal"}],
                             ["devices/mbp16"], "ssh", judge=lambda brief: True)
    assert (after.outcome, after.cls) == (before.outcome, before.cls) == ("ask", "high")

    counts = invoke("--json", "map", "devices")
    again = invoke("--json", "map", "devices")
    assert counts.exit_code == again.exit_code == 0
    assert counts.output == again.output
    assert all(not row["written"] and not row["policy_written"] for row in json.loads(again.output)["data"]["devices"])


def test_ssh_match_and_include_cannot_execute_or_escape(tmp_path):
    from connectonion.rem.ssh_devices import Config, known_hosts

    outside = tmp_path / "outside.conf"
    marker = tmp_path / "ran"
    outside.write_text("Host escaped\n HostName escape.local\n")
    ssh = _ssh(tmp_path, f"Include {outside}\nInclude link.conf\nInclude id_ed25519\n"
               f"Match exec 'touch {marker}'\n Include ../outside.conf\n"
               "Host mbp16\n HostName machine.local\nHost *.local !negative\n"
               "Host test !test\nHost selected *.pattern\n",
               "[2001:0db8::1]:2022,[2001:db8::1]:2022 ssh-ed25519 KEY\n"
               "[machine.local]:2222 ssh-ed25519 KEY\n")
    (ssh / "link.conf").symlink_to(outside)
    (ssh / "id_ed25519").write_text("Host secret-key-name\n")
    config = Config(ssh)
    assert list(config.aliases) == ["mbp16", "selected"]
    assert config.target("mbp16") is None and not marker.exists()
    assert known_hosts(ssh) == [("2001:db8::1", 2022), ("machine.local", 2222)]


def test_ssh_retarget_preserves_old_policy_and_does_not_reuse_legacy_alias(tmp_path, monkeypatch):
    from pathlib import Path
    from connectonion.network.trust import nodes
    from connectonion.rem import devices, policy_view
    from connectonion.rem.files import maintenance_lock

    book = _book(tmp_path)
    monkeypatch.setattr(devices, "local_facts", _facts)
    home = Path.home()
    registry = home / ".co" / "servers.yaml"
    registry.parent.mkdir(exist_ok=True)
    registry.write_text("servers:\n  legacy: {ssh: private@mbp16}\n  pinned: {ssh: private@192.0.2.7}\n")
    nodes.ensure(book.root, "devices/legacy", {"kind": "device", "reach": ["ssh mbp16"]})
    nodes.set_owner(book.root, "devices/legacy", mine=True)
    ssh = _ssh(home, "Host mbp16\n HostName old.example\n",
               "192.0.2.7 ssh-ed25519 KEY\n")

    def scan():
        with maintenance_lock(book.root):
            return devices.map_devices(book)

    first = scan()
    assert {row["record"] for row in first} == {"devices/studio-mac.md", "devices/mbp16.md", "devices/pinned.md"}
    old = "devices/mbp16.md"
    old_path = book.root / "devices/mbp16.policy.md"
    nodes.set_owner(book.root, old[:-3], mine=True)
    nodes.set_topic(book.root, old[:-3], "budget", ["budget"], "auto")
    # Legacy reach may coexist with a pinned discovery endpoint after an owner's edit.
    old_path.write_text(old_path.read_text().replace("kind: device\n", "kind: device\nreach: [ssh mbp16]\n"))
    book.write(old, book.read(old).replace("- Status: Unknown", "- Status: lost"))
    policy_before, page_before = old_path.read_bytes(), book.read(old)

    (ssh / "config").write_text("Host mbp16\n HostName new.example\n")
    (ssh / "known_hosts").write_text("old.example ssh-ed25519 KEY\n192.0.2.7 ssh-ed25519 KEY\n")
    second = scan()
    new = next(row["record"] for row in second if row["name"] == "mbp16" and row["written"])
    assert new not in (old, "devices/legacy.md")
    assert "new.example" in book.read(new)
    assert book.read(old) == page_before and old_path.read_bytes() == policy_before
    policy = policy_view.policies(book.root)[new]
    assert policy["unclaimed"] and not policy["edges"] and not policy["open"]
    repeated = scan()
    assert [r["record"] for r in repeated] == [r["record"] for r in second]
    assert all(not row["written"] and not row["policy_written"] for row in repeated)


def test_standard_map_discovers_ssh_devices(tmp_path, monkeypatch):
    from pathlib import Path
    from connectonion.rem import devices
    from connectonion.rem.map import build_map

    book = _book(tmp_path)
    monkeypatch.setattr(devices, "local_facts", _facts)
    _ssh(Path.home(), "Host mbp16\n", "parrot.local ssh-ed25519 KEY\n")
    result = build_map(book.root, {}, {}, skill_directories=[])
    assert {row["record"] for row in result["devices"]} == {
        "devices/studio-mac.md", "devices/mbp16.md", "devices/parrot-local.md"}
