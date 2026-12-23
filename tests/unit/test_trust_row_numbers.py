"""`co trust` accepts the row number its help has always promised (#2866).

The help said "Row number from 'co trust list'" while no resolver existed, so
`co trust remove 3` removed the identity `3` — nothing — and reported success.
These tests pin the three things that were missing: numbered rows, a resolver
that echoes the full address, and a refusal when a reference is ambiguous.
"""

import pytest
import typer

from connectonion.cli.commands import trust_commands

WHITELISTED = "0x" + "2" * 64
CONTACT = "0x" + "3" * 64
WHATSAPP = "whatsapp:+61400000000"
BLOCKED = "0x" + "4" * 64


@pytest.fixture
def co_dir(tmp_path):
    root = tmp_path / ".co"
    root.mkdir()
    (root / "whitelist.txt").write_text(f"{WHITELISTED}\n")
    (root / "contacts.txt").write_text(f"{CONTACT}\n{WHATSAPP}\n")
    (root / "blocklist.txt").write_text(f"{BLOCKED}\n")
    return root


def test_the_list_numbers_its_rows_across_sections(co_dir, capsys):
    trust_commands.handle_trust_list(co_dir=co_dir)

    shown = capsys.readouterr().out
    assert f"1  {WHITELISTED}" in shown
    assert f"2  {CONTACT}" in shown
    assert f"3  {WHATSAPP}" in shown
    assert f"4  {BLOCKED}" in shown


def test_a_row_number_resolves_and_is_echoed(co_dir, capsys):
    assert trust_commands._resolve("2", co_dir) == CONTACT

    assert f"Row 2 = {CONTACT}" in capsys.readouterr().out


def test_a_unique_prefix_resolves(co_dir):
    assert trust_commands._resolve("0x3333", co_dir) == CONTACT


def test_an_ambiguous_prefix_is_refused(co_dir, capsys):
    (co_dir / "contacts.txt").write_text(f"{CONTACT}\n0x{'3' * 63}5\n")

    with pytest.raises(typer.Exit) as raised:
        trust_commands._resolve("0x3333", co_dir)

    assert raised.value.exit_code == 2
    assert "matches 2 entries" in capsys.readouterr().out


def test_a_row_past_the_end_is_refused(co_dir, capsys):
    with pytest.raises(typer.Exit) as raised:
        trust_commands._resolve("9", co_dir)

    assert raised.value.exit_code == 2
    assert "no row 9" in capsys.readouterr().out


def test_remove_by_row_takes_out_that_address_and_never_stores_the_number(co_dir):
    trust_commands.handle_trust_remove("2", co_dir=co_dir)

    contacts = (co_dir / "contacts.txt").read_text()
    assert CONTACT not in contacts
    assert "2\n" not in contacts
    assert WHATSAPP in contacts


def test_block_by_row_blocks_the_named_address(co_dir):
    trust_commands.handle_trust_block("3", co_dir=co_dir)

    assert WHATSAPP in (co_dir / "blocklist.txt").read_text()


def test_a_full_address_passes_through_without_a_redundant_echo(co_dir, capsys):
    assert trust_commands._resolve(CONTACT, co_dir) == CONTACT

    assert CONTACT not in capsys.readouterr().out
