"""The first fleet slice with two local projects and no account or model."""

import hashlib
import json
import shutil

import pytest
from nacl.signing import SigningKey
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.rem import fleet_wire


@pytest.fixture
def devices(tmp_path, monkeypatch):
    runner = CliRunner()
    projects = [tmp_path / name for name in ("laptop", "desktop")]
    addresses = []
    for index, project in enumerate(projects, 1):
        seed = bytes([index]) * 32
        addresses.append("0x" + SigningKey(seed).verify_key.encode().hex())
        key = project / ".co/keys/agent.key"
        key.parent.mkdir(parents=True)
        key.write_bytes(seed)
    for project in projects:
        policies = project / "notes/devices"
        policies.mkdir(parents=True)
        for label, addr in zip(("laptop", "desktop"), addresses):
            (policies / f"{label}.policy.md").write_text(
                f'---\nkind: device\nstore_level: personal\nidentities:\n'
                f'  - {{id: "{addr}", type: key, verified: owner}}\n'
                'edges:\n  - {rel: belongs_to, to: me, verified: owner}\n---\n',
                encoding="utf-8",
            )

    def invoke(device, *args, json_output=True, error=None):
        monkeypatch.chdir(projects[device])
        result = runner.invoke(app, ["rem", "--root", "notes", *(["--json"] if json_output else []),
                                     "fleet", *map(str, args)])
        if error:
            assert result.exit_code == 1, (result.output, result.exception)
            assert error in (result.output + result.stderr)
        else:
            assert result.exit_code == 0, (result.output, result.exception)
            if json_output:
                return json.loads(result.stdout)["data"]
            return result.stdout_bytes

    for device in (0, 1):
        invoke(device, "pair", addresses[1 - device], "--page", "projects/fixture", "--publisher", addresses[0])
    return invoke, projects, addresses


def add(invoke, device, path, *, source="legacy", ref="mail:testbox:42", source_rev="v1", level="personal", extra=()):
    return invoke(device, "add", path, "--source", source, "--ref", ref, "--source-revision", source_rev,
                  "--version", "fixture-v1", "--level", level, *extra)


def exchange(invoke, sender, tmp_path, name, *selection):
    bundle, ack = tmp_path / (name + ".json"), tmp_path / (name + "-ack.json")
    out = invoke(sender, "export", bundle, *selection)
    if out["exported"]:
        applied = invoke(1 - sender, "apply", bundle, "--ack", ack, "--local-file")
        if applied["acknowledgment"]:
            invoke(sender, "ack", ack, "--local-file")
    return out


def test_project_history_publish_ack_and_unchanged_cycles(devices, tmp_path):
    invoke, _, _ = devices
    laptop = tmp_path / "legacy-laptop.md"
    laptop.write_bytes(b"# Aurora\r\n\r\nDelivery starts Monday.\r\n")
    desktop = tmp_path / "legacy-desktop.md"
    desktop.write_bytes(b"# Aurora\n\nOn Monday, we begin delivery.\n")
    code = tmp_path / "coding.md"
    code.write_bytes(b"# Coding decision\n\nUse the local queue.")
    synth = tmp_path / "synthesis.md"
    synth.write_bytes(b"# Aurora\r\n\r\nStart Monday with the local queue.")
    mail_a = add(invoke, 0, laptop)
    mail_b = add(invoke, 1, desktop)
    code_b = add(invoke, 1, code, source="coding", ref="codex:fixture:1")
    assert mail_a["artifact"] != mail_b["artifact"]
    assert add(invoke, 0, laptop) == mail_a

    assert exchange(invoke, 0, tmp_path, "laptop")["exported"] == 1
    assert exchange(invoke, 1, tmp_path, "desktop", "--revision", code_b["revision"])["exported"] == 1
    before = invoke(0, "status")

    invoke(1, "publish", synth, "--reviewed", invoke(1, "status")["reviewed"], "--version", "manual",
           "--level", "personal", error="Only the designated publisher")
    first = invoke(0, "publish", synth, "--reviewed", before["reviewed"], "--version", "manual",
                   "--level", "personal")
    assert first["outcome"] == "published"
    assert exchange(invoke, 1, tmp_path, "legacy")["exported"] == 1
    after = invoke(0, "status")
    assert after["input_fingerprint"] == before["input_fingerprint"]
    assert after["reviewed"] != before["reviewed"]
    assert not after["publish_due"]
    assert exchange(invoke, 0, tmp_path, "synthesis")["exported"] == 1
    for device in (0, 1):
        assert invoke(device, "show", json_output=False) == synth.read_bytes()
        assert invoke(device, "show", mail_a["revision"], json_output=False) == laptop.read_bytes()
        assert invoke(device, "show", mail_b["revision"], json_output=False) == desktop.read_bytes()
        assert invoke(device, "show", code_b["revision"], json_output=False) == code.read_bytes()
    for cycle in (1, 2):
        unchanged = invoke(0, "publish", synth, "--reviewed", after["reviewed"], "--version", "manual",
                           "--level", "personal")
        assert unchanged == {"outcome": "unchanged", "revision": first["revision"]}
        for device in (0, 1):
            assert exchange(invoke, device, tmp_path, f"unchanged-{cycle}-{device}")["file"] is None

    laptop.write_bytes(b"# Aurora\n\nDelivery is now Friday.\n")
    assert add(invoke, 0, laptop, source_rev="v2")["number"] == 2
    changed = invoke(0, "status")
    assert changed["publish_due"]
    invoke(0, "publish", synth, "--reviewed", after["reviewed"], "--version", "manual",
           "--level", "personal", error="current --reviewed token")
    synth.write_bytes(b"# Aurora\n\nStart Friday with the local queue.\n")
    second = invoke(0, "publish", synth, "--reviewed", changed["reviewed"], "--version", "manual",
                    "--level", "personal")
    assert second["revision"] != first["revision"]
    assert exchange(invoke, 0, tmp_path, "revised")["exported"] == 2
    assert invoke(1, "show", json_output=False) == synth.read_bytes()
    assert exchange(invoke, 0, tmp_path, "already-done")["exported"] == 0

    correction = add(invoke, 0, laptop, source="owner", ref="owner:fixture:1", extra=("--correction",))
    corrected = invoke(0, "status")
    assert corrected["publish_due"] and correction["revision"] in corrected["inputs"]


def test_reorder_and_crash_before_ack(devices, tmp_path, monkeypatch):
    invoke, _, _ = devices
    source = tmp_path / "source.md"
    source.write_text("one", encoding="utf-8")
    old = add(invoke, 0, source)
    source.write_text("two", encoding="utf-8")
    new = add(invoke, 0, source, source_rev="v2")
    older, newer = tmp_path / "old.json", tmp_path / "new.json"
    for row, path in ((old, older), (new, newer)):
        invoke(0, "export", path, "--revision", row["revision"])

    real_write = fleet_wire.write_packet
    with monkeypatch.context() as fault:
        def fail_ack(*args):
            raise OSError("simulated crash before writing acknowledgment")
        fault.setattr(fleet_wire, "write_packet", fail_ack)
        invoke(1, "apply", newer, "--ack", tmp_path / "lost.json", "--local-file", error="simulated crash")
    assert fleet_wire.write_packet is real_write
    ack_path = tmp_path / "ack.json"
    replay = invoke(1, "apply", newer, "--ack", ack_path, "--local-file")
    assert replay["applied"] == 0 and replay["already_present"] == 1
    assert invoke(0, "ack", ack_path, "--local-file")["acknowledged"] == 1
    assert invoke(0, "ack", ack_path, "--local-file")["already_acknowledged"] == 1
    invoke(1, "apply", older, "--ack", tmp_path / "old-ack.json", "--local-file")
    history = invoke(1, "status")["history"]
    assert len(history) == 2
    assert [row["revision"] for row in history if row["current"]] == [new["revision"]]
    assert invoke(0, "export", tmp_path / "retry.json")["exported"] == 1


def test_policy_checks_entire_revision_and_inputs(devices, tmp_path):
    invoke, projects, _ = devices
    source = tmp_path / "staged.md"
    source.write_text("Approved safe summary.", encoding="utf-8")
    add(invoke, 0, source, source="safe", ref="task:123")
    add(invoke, 0, source, source="cites", ref="mail:restricted-token:42")
    add(invoke, 0, source, source="private", ref="mail:other:1", level="sensitive")
    policy = projects[0] / "notes/devices/desktop.policy.md"
    policy.write_text(policy.read_text().replace("---\n", "---\nflow: {never: [restricted-token]}\n", 1))
    bundle = tmp_path / "safe.json"
    report = invoke(0, "export", bundle)
    assert report["exported"] == 1 and report["withheld"] == 2
    assert b"restricted-token" not in bundle.read_bytes()
    assert b"mail:other" not in bundle.read_bytes()

    source.write_text("A derived synthesis.", encoding="utf-8")
    status = invoke(0, "status")
    invoke(0, "publish", source, "--reviewed", status["reviewed"], "--version", "manual",
           "--level", "personal", error="most restrictive")
    synthesis = invoke(0, "publish", source, "--reviewed", status["reviewed"], "--version", "manual")
    no_export = tmp_path / "unsafe.json"
    report = invoke(0, "export", no_export, "--revision", synthesis["revision"])
    assert report["exported"] == 0 and report["withheld"] == 1 and not no_export.exists()

    receiving_policy = projects[1] / "notes/devices/desktop.policy.md"
    receiving_policy.write_text(receiving_policy.read_text().replace("personal", "public"))
    ack = tmp_path / "withheld-ack.json"
    assert invoke(1, "apply", bundle, "--ack", ack, "--local-file")["withheld"] == 1
    assert not ack.exists() and not invoke(1, "status")["history"]


def test_explicit_inbox_receipt_authenticates_path_sender_and_bytes(devices, tmp_path):
    invoke, projects, addresses = devices
    source = tmp_path / "staged.md"
    source.write_text("# Synthetic", encoding="utf-8")
    add(invoke, 0, source)
    bundle = tmp_path / "out.json"
    invoke(0, "export", bundle)
    inbox = projects[1] / ".co/inbox/files"
    incoming = inbox / "2026-12-06/packet.json"
    incoming.parent.mkdir(parents=True)
    shutil.copyfile(bundle, incoming)
    ack = tmp_path / "ack.json"
    log = inbox / "received.jsonl"
    receipt = {"from": addresses[1], "path": "2026-12-06/packet.json", "size": incoming.stat().st_size,
               "sha256": hashlib.sha256(incoming.read_bytes()).hexdigest()}
    log.write_text(json.dumps(receipt) + "\n")
    invoke(1, "apply", incoming, "--ack", ack, error="No authenticated co receive receipt")
    receipt["from"] = addresses[0]
    receipt["sha256"] = "0" * 64
    log.write_text(json.dumps(receipt) + "\n")
    invoke(1, "apply", incoming, "--ack", ack, error="does not match its co receive receipt")
    receipt["sha256"] = hashlib.sha256(incoming.read_bytes()).hexdigest()
    receipt["via"] = "backend"
    log.write_text(json.dumps(receipt) + "\n")
    assert invoke(1, "apply", incoming, "--ack", ack)["applied"] == 1

    outer = json.loads(bundle.read_bytes())
    outer["packet"]["items"][0]["markdown"] = "tampered"
    bundle.write_text(json.dumps(outer))
    invoke(1, "apply", bundle, "--ack", tmp_path / "tampered.json", "--local-file", error="signature")
