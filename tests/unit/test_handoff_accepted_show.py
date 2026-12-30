"""An accepted handoff is already on disk even when it came from a link."""

from connectonion.handoff import transport
from tests.unit.test_handoff_accept import RECIPIENT, _code, _invoke, _send, world  # noqa: F401


def test_accepted_link_is_readable_without_mail(world, monkeypatch):
    code = _code(_send(world))
    world["be"](RECIPIENT)
    accepted = _invoke("handoff", "accept", code, "--no-thread")
    assert accepted.exit_code == 0, accepted.output

    def offline():
        raise AssertionError("an accepted brief should not need a mailbox lookup")

    monkeypatch.setattr(transport, "fetch", offline)
    shown = _invoke("handoff", "show", "ho-1a2b3c4d")
    assert shown.exit_code == 0, shown.exception
    assert "Cookie lifetime?" in shown.output
    assert "co handoff status ho-1a2b3c4d" in shown.output
