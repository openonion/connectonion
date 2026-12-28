"""A balance query must never select arbitrary fields from the account."""
from connectonion.cli.commands.experiments import heygen


def test_account_cannot_select_an_unrelated_field(monkeypatch):
    account = {"billing_type": "profile", "profile": {"email": "owner@example.org"}}
    monkeypatch.setattr(heygen, "heygen", lambda *args: {"data": account})
    assert heygen._left() == {"billing": None, "left": None}


def test_only_the_numeric_balance_is_shown(monkeypatch):
    wallet = {"remaining_balance": 0, "owner": "owner@example.org", "credits": {"email": "private"}}
    monkeypatch.setattr(heygen, "heygen", lambda *args: {"data": {"billing_type": "wallet", "wallet": wallet}})
    assert heygen._left() == {"billing": "wallet", "left": {"remaining_balance": 0}}
