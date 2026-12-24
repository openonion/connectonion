"""The signed catalogue and Onionwright choose the compatible revision on each host."""
from types import SimpleNamespace

import pytest

from connectonion.useful_tools.browser_tools import engine


def choose(client, **options):
    return engine.resolve(engine.ONION, token_loader=lambda: "test",
                          client_factory=lambda *_: client, **options)


@pytest.mark.parametrize("latest", ["160.0.8195.45", "154.0.8037.100", "154.0.8037.58", "201.2.3.4"])
def test_request_exactly_the_drivers_latest_compatible_revision(latest):
    calls = []
    client = SimpleNamespace(
        client_version=engine.MIN_ONIONWRIGHT_VERSION,
        latest_revision=lambda: latest,
        prepare=lambda revision: calls.append(revision) or SimpleNamespace(ready=True),
    )
    assert choose(client).browser_revision == latest
    assert calls == [latest]


def test_empty_catalogue_fails_before_download_or_billing():
    client = SimpleNamespace(
        client_version=engine.MIN_ONIONWRIGHT_VERSION,
        latest_revision=lambda: None,
        prepare=lambda _: pytest.fail("no compatible artifact"),
    )
    with pytest.raises(engine.BrowserEngineError) as caught:
        choose(client)
    assert caught.value.reason == "artifact_unavailable"

    # Nobody named the engine: Chrome opens, and the reason goes with it.
    default = engine.resolve(engine.AUTO, token_loader=lambda: "test", client_factory=lambda *_: client)
    assert (default.resolved, default.reason) == (engine.SYSTEM, "artifact_unavailable")


def test_explicit_revision_does_not_query_latest():
    client = SimpleNamespace(
        client_version=engine.MIN_ONIONWRIGHT_VERSION,
        latest_revision=lambda: pytest.fail("explicit revision"),
        prepare=lambda revision: SimpleNamespace(ready=True),
    )
    assert choose(client, browser_revision="153.1.2.3").browser_revision == "153.1.2.3"


def test_old_driver_returns_upgrade_advice_before_catalogue_lookup():
    client = SimpleNamespace(client_version="0.0.17")
    with pytest.raises(engine.BrowserEngineError) as caught:
        choose(client)
    assert caught.value.reason == engine.Reason.ONIONWRIGHT_INCOMPATIBLE
    assert "install-onion" in str(caught.value)


def test_manifest_error_keeps_its_reason_and_does_not_download():
    def invalid():
        error = RuntimeError("bad catalogue")
        error.code = "manifest_invalid"
        raise error

    with pytest.raises(engine.BrowserEngineError) as caught:
        choose(SimpleNamespace(client_version=engine.MIN_ONIONWRIGHT_VERSION,
                               latest_revision=invalid, prepare=lambda _: pytest.fail("download")))
    assert caught.value.reason == "manifest_invalid"


@pytest.mark.parametrize("failure", ["disconnect", "download_failed", "checksum_mismatch"])
def test_retry_only_interrupted_transfers_before_session_creation(failure):
    from http.client import IncompleteRead

    calls = []

    def prepare(revision):
        calls.append(revision)
        if len(calls) == 1:
            if failure == "disconnect":
                raise IncompleteRead(b"partial")
            return SimpleNamespace(ready=False, capability=SimpleNamespace(reason=failure))
        return SimpleNamespace(ready=True)

    client = SimpleNamespace(client_version=engine.MIN_ONIONWRIGHT_VERSION,
                             latest_revision=lambda: "155.1.2.3", prepare=prepare)
    if failure == "checksum_mismatch":
        with pytest.raises(engine.BrowserEngineError) as caught:
            choose(client)
        assert caught.value.reason == failure and len(calls) == 1
    else:
        assert choose(client).browser_revision == "155.1.2.3"
        assert calls == ["155.1.2.3"] * 2
