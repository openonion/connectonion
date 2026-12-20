import json

import pytest

from connectonion.rem.bots import owner_profile, listing, read_bot
from connectonion.rem.files import RemError


def test_create_and_reopen_specialist(tmp_path):
    bot = "bots/custom-" + "a" * 32
    def save(**fields):
        return owner_profile(tmp_path, bot, json.dumps(fields))
    create = dict(create=True, name="Research", instructions="Review sources", shape=3, expression=2)
    view = save(**create)
    assert listing(tmp_path)[0]["expression"] == 2
    assert read_bot(tmp_path, bot[5:])["session"]["messages"] == []
    with pytest.raises(RemError):
        save(**create)
    for value in [True, -1, 16]:
        with pytest.raises(RemError):
            save(revision=view["revision"], expression=value)
    for bad in [dict(color="url(external)"), dict(shape=51), dict(color=[])]:
        with pytest.raises(RemError):
            save(revision=view["revision"], **bad)
    save(revision=view["revision"], expression=0, shape=50, color="Amber")
    assert listing(tmp_path)[0]["color"] == "Amber"
    assert owner_profile(tmp_path, bot)["expression"] == 0
    with pytest.raises(RemError):
        save(revision=view["revision"], expression=1)
    with pytest.raises(RemError):
        owner_profile(tmp_path, "bots/context-manager", json.dumps(create))


def test_host_projection_keeps_identity_and_appearance(tmp_path, monkeypatch):
    from connectonion.rem.reader import _bot_data
    from connectonion.network.trust import tools
    monkeypatch.setattr(tools, "get_self_address", lambda _: "")
    bot = "bots/custom-" + "b" * 32
    owner_profile(tmp_path, bot, json.dumps(dict(
        create=True, name="Studio", instructions="Plan", shape=50, expression=15, color="Teal")))
    rows = []
    _bot_data(tmp_path, rows, public=False)
    assert rows[0]["path"] == bot
    assert rows[0]["bot"]["shape"] == 50
    assert rows[0]["bot"]["expression"] == 15
    assert rows[0]["bot"]["color"] == "Teal"
