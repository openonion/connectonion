"""co vault: what an agent may know about an entry, and which page it belongs to."""

import pytest

from connectonion.rem import keys, vault
from connectonion.vault import entries, site

SECRET = "made-up-Secret-42"


@pytest.fixture
def notebook(tmp_path, monkeypatch):
    monkeypatch.setattr(vault, "put", lambda *a: None)
    monkeypatch.setattr(vault, "get", lambda *a: pytest.fail("finding an entry never opens the Keychain"))
    keys.add(tmp_path, "Acme", "mira@acme.example", SECRET, link="https://app.acme.example/login?next=1")
    keys.add(tmp_path, "Acme deploy", "", SECRET)
    keys.add(tmp_path, "Globex", "mira", SECRET, link="https://globex.example")
    return tmp_path


def test_find_needs_every_word_and_shows_no_value(notebook):
    found = entries.find("acme MIRA", notebook)
    assert [(e.name, e.account, e.link) for e in found] == [
        ("acme-mira-acme-example", "mira@acme.example", "https://app.acme.example/login")]
    assert len(entries.find("", notebook)) == 3
    assert SECRET not in repr(entries.find("", notebook))


def test_what_is_not_known_is_empty(notebook):
    entry = entries.get("acme-deploy", notebook)
    assert (entry.account, entry.link) == ("", "")


@pytest.mark.parametrize("name", ["", "nope", "../people/mira", "Acme"])
def test_a_name_that_is_no_entry_says_how_to_find_one(notebook, name):
    with pytest.raises(entries.VaultError, match="co vault find"):
        entries.get(name, notebook)


def test_without_a_notebook_it_says_so(tmp_path):
    with pytest.raises(entries.VaultError, match="co rem init"):
        entries.find("", tmp_path / "none")


LINK = "https://app.acme.example/login"


@pytest.mark.parametrize("page, link", [
    ("https://app.acme.example/", LINK),
    ("https://app.acme.example:443/a?b#c", LINK),
    ("https://www.globex.example/in", "https://globex.example"),
    ("https://APP.acme.example/", "app.acme.example"),  # the Keychain saves a bare host
    ("http://127.0.0.1:8000/login", "http://127.0.0.1:8000/"),
    ("https://xn--mnchen-3ya.example/", "https://münchen.example/"),
])
def test_the_same_site(page, link):
    assert site.same(page, link)


@pytest.mark.parametrize("page", [
    "http://app.acme.example/",                 # not encrypted
    "https://app.acrne.example/",               # rn for m
    "https://acme.example/",
    "https://login.acme.example/",
    "https://app.acme.example.evil.example/",
    "https://app.acme.example@evil.example/",
    "https://app.acme.example:8443/",
    "https://аpp.acme.example/",                # a Cyrillic а
    "file:///app.acme.example/login", "about:blank", "", "https://[bad/",
])
def test_another_site(page):
    assert not site.same(page, LINK)


@pytest.mark.parametrize("link", ["", "Unknown", "android://abc@com.acme/", "http://acme.example", "Acme"])
def test_an_entry_without_a_safe_site_matches_nothing(link):
    assert site.site(link) is None
    assert not site.same(link, link)
