from datetime import datetime, timedelta, timezone

from nacl.signing import SigningKey

from connectonion.rem import device_discovery, task_records

NOW = datetime(2026, 12, 7, 10, tzinfo=timezone.utc)
ACCOUNT = "google:12345"


def keys():
    key = SigningKey.generate()
    return {"address": "0x" + key.verify_key.encode().hex(), "signing_key": key}


class Mailbox:
    account = ACCOUNT

    def __init__(self):
        self.drafts = {}

    def account_id(self):
        return self.account

    def cards(self):
        return list(self.drafts.items())

    def save_card(self, draft_id, body):
        self.drafts[draft_id or str(len(self.drafts) + 1)] = body


def test_two_notebooks_discover_each_other_and_repeat_safely(tmp_path):
    gmail, a, b = Mailbox(), keys(), keys()
    root_a, root_b = tmp_path / "a", tmp_path / "b"
    assert device_discovery.scan(root_a, gmail, a, "Main Mac", at=NOW)["devices"] == []
    second = device_discovery.scan(root_b, gmail, b, "Old MBP", at=NOW)
    first = device_discovery.scan(root_a, gmail, a, "Main Mac", at=NOW)
    again = device_discovery.scan(root_a, gmail, a, "Main Mac", at=NOW)
    assert first["devices"][0]["address"] == b["address"]
    assert second["devices"][0]["address"] == a["address"]
    assert again["published"] == "unchanged"
    assert len(gmail.drafts) == 2
    for root, result in ((root_a, first), (root_b, second)):
        task, = task_records.listing(root)
        assert task["id"] == result["devices"][0]["task"]
        assert task["status"] == "open"
        assert task["asking"]["options"] == ["是我的", "不是"]
        assert not list(root.glob("devices/*"))
        assert not list(root.rglob("flows.jsonl"))


def test_recreated_draft_and_rename_do_not_open_a_second_task(tmp_path):
    gmail, local, peer = Mailbox(), keys(), keys()
    device_discovery.scan(tmp_path / "peer", gmail, peer, "Old MBP", at=NOW)
    first = device_discovery.scan(tmp_path / "local", gmail, local, "Main Mac", at=NOW)
    gmail.drafts["replacement"] = gmail.drafts.pop("1")
    device_discovery.scan(tmp_path / "peer", gmail, peer, "Renamed Mac", at=NOW + timedelta(days=1))
    again = device_discovery.scan(tmp_path / "local", gmail, local, "Main Mac", at=NOW + timedelta(days=1))
    assert again["devices"][0]["task"] == first["devices"][0]["task"]
    assert len(task_records.listing(tmp_path / "local")) == 1
    assert again["devices"][0]["name"] == "Renamed Mac"


def test_bad_and_different_account_cards_are_ignored(tmp_path):
    gmail, local, peer = Mailbox(), keys(), keys()
    gmail.drafts["other"] = device_discovery.encode_card(peer, "Other", "google:9876", NOW)
    gmail.drafts["bad-signature"] = device_discovery.encode_card(peer, "Original", ACCOUNT, NOW).replace(
        "Original", "Changed")
    gmail.drafts["damaged"] = "not JSON"
    gmail.drafts["recipient"] = None
    report = device_discovery.scan(tmp_path, gmail, local, "Main Mac", at=NOW)
    assert report["devices"] == []
    assert report["ignored"] == 4
    assert task_records.listing(tmp_path) == []


def test_cli_writes_a_pending_task_to_the_selected_root(tmp_path, monkeypatch):
    import json

    from typer.testing import CliRunner

    from connectonion.cli.main import app
    from connectonion.rem import gmail_device_cards
    from connectonion.useful_tools import gmail
    import connectonion.project

    mailbox, local = Mailbox(), keys()
    now = datetime.now(timezone.utc)
    mailbox.drafts["old"] = device_discovery.encode_card(keys(), "Old MBP [personal]", ACCOUNT, now)
    monkeypatch.setattr(connectonion.project, "project_identity", lambda: local)
    monkeypatch.setattr(gmail, "Gmail", lambda: object())
    monkeypatch.setattr(gmail_device_cards, "GmailDeviceCards", lambda gmail: mailbox)

    runner = CliRunner()
    args = ["rem", "--root", str(tmp_path), "--json", "devices", "scan"]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, (result.output, result.exception)
    data = json.loads(result.stdout)["data"]
    task, = task_records.listing(tmp_path)
    assert data["devices"][0]["task"] == task["id"]
    assert task["asking"]["text"].startswith("Old MBP [personal] (")
    display = runner.invoke(app, [arg for arg in args if arg != "--json"])
    assert display.exit_code == 0, (display.output, display.exception)
    assert "Old MBP [personal]" in display.stdout
    help_result = runner.invoke(app, ["rem", "devices", "scan", "--help"])
    assert "Undo:" in help_result.stdout


def test_concurrent_first_scans_keep_one_draft_for_this_device(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    class SlowMailbox(Mailbox):
        ready = Event()
        overlap = Event()

        def account_id(self):
            if self.ready.is_set():
                self.overlap.set()
            return super().account_id()

        def save_card(self, draft_id, body):
            self.ready.set()
            assert self.overlap.wait(timeout=5)
            super().save_card(draft_id, body)

    gmail, local = SlowMailbox(), keys()
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(device_discovery.scan, tmp_path, gmail, local, "Main Mac", at=NOW)
        assert gmail.ready.wait(timeout=5)
        second = pool.submit(device_discovery.scan, tmp_path, gmail, local, "Main Mac", at=NOW)
        assert {job.result(timeout=10)["published"] for job in (first, second)} == {"created", "unchanged"}
    assert len(gmail.drafts) == 1


def test_flood_keeps_existing_questions_and_defers_the_rest(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    mailbox, local = Mailbox(), keys()
    for index in range(50):
        mailbox.drafts[str(index + 100)] = device_discovery.encode_card(
            keys(), f"Device {index}", ACCOUNT, NOW + timedelta(seconds=index))
    with ThreadPoolExecutor(max_workers=2) as pool:
        reports = list(pool.map(lambda _: device_discovery.scan(tmp_path, mailbox, local, "Main", at=NOW), range(2)))

    assert [report["deferred"] for report in reports] == [40, 40]
    assert [row["task"] for row in reports[0]["devices"]] == [row["task"] for row in reports[1]["devices"]]
    assert len(task_records.listing(tmp_path)) == 10
    first = reports[0]["devices"][0]["task"]
    task_records.append(tmp_path, first, "owner", "ignore")
    later = device_discovery.scan(tmp_path, mailbox, local, "Main", at=NOW)
    assert later["deferred"] == 39
    assert sum(row["status"] == "open" for row in later["devices"]) == 10
    assert next(row for row in later["devices"] if row["task"] == first)["status"] == "ignored"
    assert not list(tmp_path.rglob("flows.jsonl"))


def test_verify_requires_two_fresh_signed_cards_for_this_account():
    import pytest
    from connectonion.rem.device_verify import check_cards
    from connectonion.rem.files import RemError

    mailbox, a, b = Mailbox(), keys(), keys()
    now = datetime.now(timezone.utc)
    mailbox.drafts["a"] = device_discovery.encode_card(a, "A", ACCOUNT, now)
    for account, seen in (("google:999", now), (ACCOUNT, now - timedelta(hours=36))):
        mailbox.drafts["b"] = device_discovery.encode_card(b, "B", account, seen)
        with pytest.raises(RemError, match="fresh"):
            check_cards(mailbox, a["address"], b["address"])
    mailbox.drafts["b"] = device_discovery.encode_card(b, "B", ACCOUNT, now)
    assert check_cards(mailbox, a["address"], b["address"]) == ACCOUNT
    with pytest.raises(RemError, match="different device"):
        check_cards(mailbox, a["address"], a["address"])


def test_live_device_check_round_trip_and_account_mismatch():
    from concurrent.futures import ThreadPoolExecutor
    import socket
    import pytest
    from connectonion.rem.device_verify import exchange, respond
    from connectonion.rem.files import RemError

    a, b = keys(), keys()

    def serve(sock, account):
        with sock, sock.makefile("r") as reader, sock.makefile("w") as writer:
            respond(b, a["address"], account, reader, writer)

    for account in (ACCOUNT, None, "google:999"):
        client, server = socket.socketpair()
        client.settimeout(5)
        server.settimeout(5)
        with ThreadPoolExecutor(1) as pool, client, client.makefile("r") as reader, client.makefile("w") as writer:
            host = pool.submit(serve, server, account)
            if account != "google:999":
                exchange(a, b["address"], account, reader, writer)
                host.result()
            else:
                with pytest.raises(RemError, match="Missing"):
                    exchange(a, b["address"], ACCOUNT, reader, writer)
                with pytest.raises(RemError, match="accounts differ"):
                    host.result()


def test_unexpected_peer_refused_before_reply():
    import io
    import json
    import pytest
    from connectonion.network import sealed
    from connectonion.rem.device_verify import respond
    from connectonion.rem.files import RemError

    a, b, other = keys(), keys(), keys()
    hello, _ = sealed.client_hello(other, b["address"])
    output = io.StringIO()
    with pytest.raises(RemError, match="Unexpected"):
        respond(b, a["address"], ACCOUNT, io.StringIO(json.dumps(hello)), output)
    assert not output.getvalue()

def test_staggered_nightly_scans_keep_both_cards_fresh(tmp_path):
    from connectonion.rem.device_verify import check_cards

    gmail, a, b = Mailbox(), keys(), keys()
    device_discovery.scan(tmp_path / "b", gmail, b, "B", at=NOW)
    for day in range(1, 4):
        at = NOW + timedelta(days=day, minutes=5 - day)
        device_discovery.scan(tmp_path / "a", gmail, a, "A", at=at)
        assert check_cards(gmail, a["address"], b["address"], now=at) == ACCOUNT
        device_discovery.scan(tmp_path / "b", gmail, b, "B", at=at + timedelta(minutes=5))
    assert len(gmail.drafts) == 2
