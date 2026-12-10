"""`co auth microsoft` hands over the one link an organisation's admin opens (oo-api#310).

Most companies block employees from approving apps. Microsoft then shows
"Need admin approval" and the sign-in never comes back, or comes back refused.
The command used to say only "IT may need to approve OpenOnion once", so a
customer's IT admin was sent a hand-built v1 consent link, approved, and landed
on a JSON error (oo-api#308). The command now prints the link itself: approve
once and everyone's `co auth microsoft` works.
"""

import pytest
import typer

from connectonion.backend import backend_url
from connectonion.cli.commands import auth_commands


def _link():
    return f"{backend_url()}/api/v1/oauth/microsoft/admin-consent"


def _refused(monkeypatch, capsys, core):
    monkeypatch.setattr(auth_commands, "load_api_key", lambda: "key")
    monkeypatch.setattr(auth_commands, "_interactive", lambda: False)

    def refuse(api_key, profile):
        raise auth_commands._Refused("access_denied AADSTS65001")

    monkeypatch.setattr(auth_commands, "_authorize_microsoft", refuse)
    with pytest.raises(typer.Exit):
        auth_commands.handle_microsoft_auth(core=core)
    return capsys.readouterr().out


def test_a_refused_full_sign_in_prints_the_admin_link(monkeypatch, capsys):
    assert _link() in _refused(monkeypatch, capsys, core=False).replace("\n", "")


def test_a_refused_core_sign_in_prints_the_admin_link(monkeypatch, capsys):
    assert _link() in _refused(monkeypatch, capsys, core=True).replace("\n", "")
