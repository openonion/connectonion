"""An ownership token moves only after the sending scheduler has stopped."""

import pytest
from connectonion import address
from connectonion.rem import mail_collector as mc, service
from connectonion.rem.files import RemError, state_path, write_json, read_json


@pytest.fixture
def pair(tmp_path, monkeypatch):
    devices = [address.generate(), address.generate()]
    roots = [tmp_path / "one", tmp_path / "two"]
    for i, root in enumerate(roots):
        root.mkdir()
        from connectonion.network.trust import nodes

        peer = devices[1 - i]["address"]
        nodes._edit(
            root,
            "devices/second",
            lambda data: data.update(
                store_level="sensitive",
                identities=[dict(id=peer, verified="owner")],
                edges=[dict(rel="belongs_to", to="me", verified="owner")],
            ),
        )
        monkeypatch.setattr(mc, "account", lambda client: "google:123")
        monkeypatch.setattr(service, "mail_client", lambda kind: object())
        monkeypatch.setattr(mc, "trusted", lambda *args: None)
        mc.bind(root, devices[i], devices[1 - i]["address"], devices[0]["address"])
    mc.transfer(roots[1], devices[1], tmp_path / "begin")
    mc.accept(roots[0], devices[0], tmp_path / "begin")
    return roots, devices


def test_skip_transfer_replay_and_resume(pair, tmp_path, monkeypatch):
    (a, b), (ka, kb) = pair
    monkeypatch.setattr(mc, "identity", lambda: kb)
    monkeypatch.setattr(service, "mail_client", lambda kind: pytest.fail("standby touched Gmail"))
    assert not mc.sources(b, {"gmail": {"kind": "gmail"}})
    assert not service._selected_sources(b, "").get("gmail")
    monkeypatch.setattr(service, "mail_client", lambda kind: object())
    cursor = {"scanned_until": "2026-01-02", "pending": {"x": [{"id": "m1"}]}}
    write_json(state_path(a, "progress.json"), {"gmail": cursor, "other": 123})
    items = [{"source": "gmail:m1", "reference": "gmail:1", "text": "v1"}]
    mc.remember(a, items, "gmail", "distilled")
    sealed = tmp_path / "file"
    mc.transfer(a, ka, sealed)
    assert b"distilled" not in sealed.read_bytes()
    assert not mc.sources(a, {"gmail": {"kind": "gmail"}})
    with pytest.raises(RemError):
        mc.fence(a, "gmail", 0)
    mc.accept(b, kb, sealed)
    assert read_json(state_path(b, "progress.json"), {}) == {"gmail": cursor}
    assert mc.cached(b, items, "gmail") == "distilled"
    assert mc.cached(b, [dict(items[0], text="v2")], "gmail") is None
    assert mc.sources(b, {"gmail": {"kind": "gmail"}})
    mc.transfer(b, kb, tmp_path / "back")
    with pytest.raises(RemError):
        mc.accept(b, kb, sealed)
    mc.accept(a, ka, tmp_path / "back")
    assert mc.status(a)["epoch"] == 2


def test_lost_token_or_wrong_account_never_promotes(pair, tmp_path, monkeypatch):
    (a, b), (ka, kb) = pair
    mc.transfer(a, ka, tmp_path / "lost")
    mc.transfer(a, ka, tmp_path / "retry")
    monkeypatch.setattr(mc, "account", lambda client: "google:999")
    with pytest.raises(RemError, match="account"):
        mc.accept(b, kb, tmp_path / "retry")
    assert not mc.status(a)["active"] and not mc.status(b)["active"]
    assert mc.mailbox_id("outlook", "id", "t1") != mc.mailbox_id("outlook", "id", "t2")
    assert mc.mailbox_id("gmail", "1") != mc.mailbox_id("gmail", "2")


def test_scheduler_skips_before_client_and_model(pair, monkeypatch):
    from connectonion.rem.config import default_config

    (a, b), (ka, kb) = pair
    monkeypatch.setattr(mc, "identity", lambda: kb)
    monkeypatch.setattr(service, "mail_client", lambda kind: pytest.fail("standby opened Gmail"))
    batch = service.prepare_sync(
        b,
        {"gmail": {"kind": "gmail", "enabled": True, "consented": True}},
        {},
        default_config(),
        runner=lambda *a: pytest.fail("model"),
        include_local=False,
    )
    assert batch["done"] and batch["record"]["runner_attempts"] == 0
    state_path(b, mc.STATE).unlink()
    with pytest.raises(RemError, match="paused"):
        mc.sources(b, {"gmail": {"kind": "gmail"}})


def test_empty_gmail_does_not_fence_next_session(pair, monkeypatch):
    from connectonion.rem.source import Batch
    from connectonion.rem.config import default_config, prepare

    (root, _), (ka, _) = pair
    prepare(root)
    monkeypatch.setattr(mc, "identity", lambda: ka)
    monkeypatch.setattr(service, "collect_mail", lambda *a, **k: Batch([], {}))
    monkeypatch.setattr(service, "collect", lambda *a, **k: Batch([dict(source="codex:1", text="one")], {}))
    batch = service.prepare_sync(
        root,
        {"gmail": {"kind": "gmail"}, "codex": {"kind": "codex"}},
        {},
        default_config(),
        runner=lambda: None,
        include_local=False,
    )
    assert batch["kind"] == "codex" and batch["collector_epoch"] is None


def test_policy_checked_again_on_reissue(pair, tmp_path):
    from connectonion.network.trust import nodes

    (a, b), (ka, kb) = pair
    nodes._edit(a, "devices/second", lambda config: config.update(store_level="public"))
    with pytest.raises(RemError, match="sensitive"):
        mc.transfer(a, ka, tmp_path / "refused")
    assert mc.status(a)["active"]
    nodes._edit(a, "devices/second", lambda config: config.update(store_level="sensitive"))
    mc.transfer(a, ka, tmp_path / "first")
    nodes.set_never(a, "devices/second", "mail")
    with pytest.raises(RemError, match="sensitive"):
        mc.transfer(a, ka, tmp_path / "retry")
    assert not (tmp_path / "retry").exists()
