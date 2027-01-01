"""Signed [CO-NODE] reports: verification, and whitelist rules that ignore From."""

import json

import pytest
import yaml

from connectonion.address import generate
from connectonion.network.co_node import (
    NodeReportError,
    build_report,
    discover_messages,
    parse_email,
    render_email,
    verify_report,
)
from connectonion.network.trust.tools import block
from connectonion.useful_tools.send_email import _plain_text_as_html


@pytest.fixture(autouse=True)
def _no_node_mail_env(monkeypatch):
    monkeypatch.delenv("CO_NODE_SECRET", raising=False)
    monkeypatch.delenv("CO_NODE_ANNOUNCE", raising=False)


def facts(**overrides):
    base = dict(
        alias="laptop",
        name="laptop",
        hostname="laptop",
        os_name="Linux",
        co_version="1.9.8a19",
        installed_tools=["node", "codex"],
        project_dir="demo",
        relay_status="unknown",
        updated_at="2026-12-13T05:45:00Z",
        opt_in=False,
    )
    base.update(overrides)
    return base


def signed(identity=None, **overrides):
    return build_report(identity or generate(), **facts(**overrides))


def mail(report, sender="stranger@example.com"):
    subject, body = render_email(report)
    return {"subject": subject, "body": body, "from": sender}


def listed(path):
    if not path.exists():
        return []
    return [
        line.strip() for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    ]


def test_report_round_trips_and_uses_the_standard_subject():
    report = signed()
    assert verify_report(report) == ""
    assert report["installed_tools"] == ["codex", "node"]
    subject, body = render_email(report)
    assert subject == f"[CO-NODE] laptop ({report['address'][:6]}...{report['address'][-4:]})"
    parsed = parse_email(subject, body)
    assert parsed["ok"]
    assert parsed["report"]["address"] == report["address"]
    assert parse_email(f"Re: {subject}", body)["ok"]


def test_signing_is_deterministic_and_tool_order_does_not_matter():
    identity = generate()
    first = build_report(identity, **facts(installed_tools=["node", "codex"]))
    second = build_report(identity, **facts(installed_tools=["codex", "node"]))
    assert first["signature"] == second["signature"]


def test_private_material_and_the_shared_secret_stay_out_of_the_report():
    identity = generate()
    secret = "correct-horse-battery"
    report = build_report(identity, **facts(owner_secret=secret, project_dir="/home/alice/secret-client"))
    blob = json.dumps(report)
    assert secret not in blob
    assert identity["seed_phrase"] not in blob
    assert "signing_key" not in report
    assert report["project_dir"] == "secret-client"
    assert "/home/alice" not in blob
    assert report["owner_proof"] != secret


def test_a_secret_shaped_field_is_refused_before_it_is_signed():
    with pytest.raises(NodeReportError):
        build_report(generate(), **facts(alias="sk-live-secret"))
    with pytest.raises(NodeReportError):
        build_report(generate(), **facts(owner_secret="short"))


def test_relay_url_is_not_copied_into_the_report(tmp_path):
    (tmp_path / "host.yaml").write_text("relay_url: wss://secret.internal/ws\n", encoding="utf-8")
    report = build_report(generate(), **facts(relay_status=None), co_dir=tmp_path)
    assert report["relay_status"] == "configured"
    assert "secret.internal" not in json.dumps(report)


def test_tampered_payload_and_forged_signature_do_not_verify():
    report = signed()
    tampered = dict(report)
    tampered["hostname"] = "evil-host"
    assert verify_report(tampered) == "signature mismatch"

    forged = dict(report)
    forged["signature"] = "ab" * 64
    assert verify_report(forged) == "signature mismatch"


def test_yaml_and_html_bodies_still_verify():
    report = signed()
    subject, _body = render_email(report)
    block = yaml.safe_dump(report)
    parsed = parse_email(subject, f"note\n\n--- co-node ---\n{block}--- end co-node ---\n")
    assert parsed["ok"], parsed["reason"]

    html_body = _plain_text_as_html(render_email(report)[1])
    assert "<p>" in html_body
    assert parse_email(subject, html_body)["ok"]


def test_ordinary_mail_is_ignored_and_a_bad_block_is_rejected(tmp_path):
    report = signed()
    subject, body = render_email(report)
    forged_body = body.replace(
        f'"hostname":"{report["hostname"]}"', '"hostname":"evil-host"', 1,
    )
    findings = discover_messages(
        [
            {"subject": "Lunch Thursday", "body": "Are you free?", "from": "owner@example.com"},
            {"subject": subject, "body": forged_body, "from": "owner@example.com"},
        ],
        co_dir=tmp_path,
    )
    assert [item["level"] for item in findings] == ["rejected"]
    assert findings[0]["reason"] == "signature mismatch"
    assert listed(tmp_path / "contacts.txt") == []
    assert listed(tmp_path / "whitelist.txt") == []
    assert not (tmp_path / "nodes.json").exists()


def test_from_header_registers_a_contact_and_does_not_whitelist(tmp_path):
    report = signed()
    findings = discover_messages(
        [mail(report, sender="owner@example.com")],
        co_dir=tmp_path,
    )
    assert findings[0]["level"] == "contact"
    assert findings[0]["proofs"] == ("signature",)
    assert listed(tmp_path / "contacts.txt") == [report["address"]]
    assert listed(tmp_path / "whitelist.txt") == []
    saved = json.loads((tmp_path / "nodes.json").read_text(encoding="utf-8"))
    assert saved["nodes"][report["address"]]["hostname"] == "laptop"
    assert "owner_proof" not in saved["nodes"][report["address"]]


def test_sent_items_shared_secret_or_named_opt_in_can_whitelist(tmp_path):
    sent_report = signed(hostname="sent-box")
    message = mail(sent_report)
    sent_findings = discover_messages([], [message], co_dir=tmp_path)
    assert sent_findings[0]["level"] == "whitelist"
    assert "sent" in sent_findings[0]["proofs"]

    secret = "correct-horse-battery"
    secret_report = signed(hostname="secret-box", owner_secret=secret)
    secret_findings = discover_messages(
        [mail(secret_report, sender="anyone@example.com")],
        co_dir=tmp_path,
        owner_secret=secret,
    )
    assert secret_findings[0]["level"] == "whitelist"

    wrong = discover_messages(
        [mail(secret_report)],
        co_dir=tmp_path,
        owner_secret="a-different-phrase",
    )
    assert wrong[0]["level"] == "contact"

    asked = signed(hostname="asked-box", opt_in=True)
    assert discover_messages([mail(asked)], co_dir=tmp_path)[0]["level"] == "contact"

    other = signed(hostname="other-box")
    named = discover_messages(
        [mail(asked), mail(other)],
        co_dir=tmp_path,
        accept_opt_in={asked["address"].upper()},
    )
    by_address = {item["address"]: item["level"] for item in named}
    assert by_address[asked["address"]] == "whitelist"
    assert by_address[other["address"]] == "contact"


def test_subject_must_name_the_signed_address():
    report = signed()
    _subject, body = render_email(report)
    other = generate()["address"]
    spoofed = f"[CO-NODE] laptop ({other[:6]}...{other[-4:]})"
    parsed = parse_email(spoofed, body)
    assert parsed["ok"] is False
    assert parsed["reason"] == "subject does not match the signed address"


def test_extra_or_secret_fields_are_rejected(tmp_path):
    report = signed()
    subject, body = render_email(report)
    payload = json.loads(body.split("--- co-node ---", 1)[1].split("--- end co-node ---", 1)[0])

    with_admin = dict(payload, admin=True)
    admin_body = body.replace(json.dumps(payload, sort_keys=True, separators=(",", ":")),
                              json.dumps(with_admin, sort_keys=True, separators=(",", ":")))
    assert parse_email(subject, admin_body)["reason"].startswith("unknown report fields")

    with_key = dict(payload, signing_key="not-a-real-key")
    key_body = body.replace(json.dumps(payload, sort_keys=True, separators=(",", ":")),
                            json.dumps(with_key, sort_keys=True, separators=(",", ":")))
    rejected = discover_messages(
        [{"subject": subject, "body": key_body, "from": "owner@example.com"}],
        co_dir=tmp_path,
    )
    assert rejected[0]["level"] == "rejected"
    assert "secret fields" in rejected[0]["reason"]
    assert listed(tmp_path / "whitelist.txt") == []


def test_blocked_and_self_are_not_promoted(tmp_path):
    report = signed()
    block(report["address"], co_dir=tmp_path)
    blocked = discover_messages([mail(report)], [mail(report)], co_dir=tmp_path)
    assert blocked[0]["level"] == "blocked"
    assert listed(tmp_path / "whitelist.txt") == []
    assert listed(tmp_path / "contacts.txt") == []

    own = signed(hostname="this-machine")
    discovered = discover_messages(
        [], [mail(own)], co_dir=tmp_path, self_address=own["address"],
    )
    assert discovered[0]["level"] == "self"
    assert own["address"] not in listed(tmp_path / "whitelist.txt")
    assert own["address"] not in listed(tmp_path / "contacts.txt")


def test_trust_does_not_drop_and_metadata_follows_the_newer_report(tmp_path):
    identity = generate()
    older = build_report(identity, **facts(hostname="old-name", updated_at="2026-12-13T05:00:00Z"))
    newer = build_report(identity, **facts(hostname="new-name", updated_at="2026-12-13T06:00:00Z"))
    discover_messages([], [mail(older)], co_dir=tmp_path)
    discover_messages([mail(newer, sender="whoever@example.com")], co_dir=tmp_path)

    assert listed(tmp_path / "whitelist.txt") == [older["address"]]
    saved = json.loads((tmp_path / "nodes.json").read_text(encoding="utf-8"))
    assert saved["nodes"][older["address"]]["hostname"] == "new-name"
    assert saved["nodes"][older["address"]]["trust"] == "whitelist"
    assert listed(tmp_path / "contacts.txt").count(older["address"]) == 1


def test_announce_hook_sends_only_when_asked_and_mail_is_configured(monkeypatch):
    from connectonion.cli.commands.setup_commands import _announce_node_if_asked
    from connectonion.network.co_node import announce_after_setup

    _announce_node_if_asked()

    monkeypatch.setenv("CO_NODE_ANNOUNCE", "1")
    monkeypatch.delenv("OPENONION_API_KEY", raising=False)
    monkeypatch.delenv("AGENT_EMAIL", raising=False)
    quiet = announce_after_setup(identity=generate())
    assert quiet["sent"] is False
    assert quiet["reason"] == "email is not configured"

    monkeypatch.setenv("OPENONION_API_KEY", "test-key")
    monkeypatch.setenv("AGENT_EMAIL", "me@example.com")
    identity = generate()
    sent = {}

    def fake_send(to, subject, body):
        sent["to"] = to
        sent["subject"] = subject
        sent["body"] = body
        return {"success": True, "message_id": "m1"}

    result = announce_after_setup(identity=identity, send=fake_send)
    assert result["sent"] is True
    assert sent["to"] == "me@example.com"
    assert sent["subject"].startswith("[CO-NODE] ")
    parsed = parse_email(sent["subject"], sent["body"])
    assert parsed["ok"]
    assert identity["seed_phrase"] not in sent["body"]
    assert "signing_key" not in sent["body"]


def test_dry_run_prints_a_report_and_does_not_send(tmp_path):
    from connectonion.cli.commands.node_commands import handle_node_announce

    calls = []
    result = handle_node_announce(
        co_dir=tmp_path,
        identity=generate(),
        dry_run=True,
        send=lambda *args: calls.append(args),
    )
    assert calls == []
    assert result["sent"] is False
    assert parse_email(result["subject"], result["body"])["ok"]


def test_node_help_names_the_effect_and_the_way_back():
    from typer.testing import CliRunner

    from connectonion.cli.main import app

    runner = CliRunner()
    pages = {
        ("node",): "Writes",
        ("node", "report"): "Read-only",
        ("node", "announce"): "Sends",
        ("node", "discover"): "Writes",
    }
    for args, effect in pages.items():
        result = runner.invoke(app, [*args, "--help"])
        assert result.exit_code == 0, result.stdout
        text = result.stdout or ""
        assert effect in text
        assert "Example:" in text
        assert "Back:" in text
