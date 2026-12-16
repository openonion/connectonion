"""`co trust unblock` said "unblocked" and the address stayed blocked (#3563).

Read in the code, 2026-11-30. Membership folds case and understands `*`:

    agent_id = agent_id.strip().lower() ... if _matches(agent_id, line.lower())

Removal compared the stored line to what was typed, exactly, and returned True whether or not a line left:

    lines = [line for line in entries if line.strip() != client_id]
    if len(lines) == len(entries):
        return True

So `unblock 0xABC…` against a stored `0xabc…`, or against the wildcard line that actually blocks it,
printed success and changed nothing; and `remove` in the other direction left an address admitted while
saying it was a stranger. Removing now uses the comparison membership uses, says what it removed, and
says so when nothing matched or when a wildcard line still covers the address. A wildcard line is named,
not deleted: it may cover other addresses the operator meant.

The same functions rewrote the file with read-then-write and no lock, from the CLI, the HTTP admin routes
and the WS admin commands at once. One writer function now holds a lock and replaces the file atomically.

And a blocked address that is also in admins.txt ran as admin on EXEC and Remote Browser, because those
gates asked `is_admin` first; revocation already asked `blocked` first. Blocked wins everywhere.
"""

import json
import threading
from unittest.mock import patch

import pytest

from connectonion.network.trust import tools

LOWER = "0x" + "ab" * 32
UPPER = "0x" + "AB" * 32


@pytest.fixture
def co(tmp_path):
    co = tmp_path / ".co"
    co.mkdir()
    return co


def lines(co, name):
    path = co / f"{name}.txt"
    return path.read_text().split() if path.exists() else []


def test_unblock_finds_the_line_whatever_case_it_was_typed_in(co):
    tools.block(LOWER, "spam", co)

    said = tools.unblock(UPPER, co)

    assert not tools.is_blocked(LOWER, co)
    assert lines(co, "blocklist") == []
    assert "unblocked" in said


def test_unblock_of_an_address_that_is_not_blocked_says_nothing_changed(co):
    tools.block("0x" + "cd" * 32, "", co)

    said = tools.unblock(LOWER, co)

    assert "nothing changed" in said
    assert len(lines(co, "blocklist")) == 1


def test_a_wildcard_line_that_still_blocks_is_named_and_kept(co):
    (co / "blocklist.txt").write_text("0xab*\n")

    said = tools.unblock(LOWER, co)

    assert tools.is_blocked(LOWER, co)
    assert "still blocked" in said and "0xab*" in said
    assert lines(co, "blocklist") == ["0xab*"], "the line may cover others; the operator edits it"


def test_remove_takes_the_address_out_whatever_case_it_was_typed_in(co):
    tools.promote_to_contact(LOWER, co)
    tools.promote_to_whitelist(LOWER, co)

    said = tools.demote_to_stranger(UPPER, co)

    assert tools.get_level(LOWER, co) == "stranger"
    assert "demoted to stranger" in said


def test_remove_says_when_a_wildcard_line_still_admits_the_address(co):
    (co / "whitelist.txt").write_text("0xab*\n")

    said = tools.demote_to_stranger(LOWER, co)

    assert tools.get_level(LOWER, co) == "whitelist"
    assert "still" in said and "0xab*" in said and "whitelist" in said


def test_remove_of_a_stranger_says_nothing_changed(co):
    assert "nothing changed" in tools.demote_to_stranger(LOWER, co)


def test_the_cli_exits_non_zero_when_nothing_changed(co, capsys):
    import typer

    from connectonion.cli.commands import trust_commands

    (co / "blocklist.txt").write_text("0xab*\n")
    for handler in (trust_commands.handle_trust_unblock, trust_commands.handle_trust_remove,
                    trust_commands.handle_admin_remove):
        with pytest.raises((SystemExit, typer.Exit)) as stopped:
            handler(LOWER, co_dir=co)
        assert getattr(stopped.value, "exit_code", getattr(stopped.value, "code", None)) == 1
    assert "✓" not in capsys.readouterr().out


def test_the_cli_still_succeeds_when_it_removed_something(co, capsys):
    from connectonion.cli.commands import trust_commands

    tools.block(LOWER, "", co)
    trust_commands.handle_trust_unblock(UPPER, co_dir=co)

    assert "unblocked" in capsys.readouterr().out


def test_writers_at_the_same_time_lose_nothing(co):
    addresses = ["0x" + f"{n:02x}" * 32 for n in range(40)]
    for address in addresses[:20]:
        tools.promote_to_contact(address, co)
    threads = [threading.Thread(target=tools.promote_to_contact, args=(address, co)) for address in addresses[20:]]
    threads += [threading.Thread(target=tools.demote_to_stranger, args=(address, co)) for address in addresses[:20]]

    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(lines(co, "contacts")) == sorted(addresses[20:])


def test_a_write_that_dies_halfway_leaves_the_old_list(co):
    tools.block(LOWER, "", co)
    tools.block("0x" + "cd" * 32, "", co)

    with patch("os.replace", side_effect=OSError("disk full")), pytest.raises(OSError):
        tools.unblock(LOWER, co)

    assert len(lines(co, "blocklist")) == 2
    assert [path.name for path in co.iterdir() if "blocklist" in path.name and path.suffix == ".txt"] == ["blocklist.txt"]


def test_the_record_says_who_made_the_change_when_that_is_known(co):
    tools.block(LOWER, "spam", co, by="0x" + "ee" * 32)
    tools.unblock(LOWER, co)

    rows = [json.loads(row) for row in (co / "approvals.jsonl").read_text().splitlines()]

    assert rows[0]["who"] == "key:0x" + "ee" * 32
    assert "who" not in rows[1], "not known here: nothing is invented"


class TestBlockedWinsOverAdmin:
    ADMIN_AND_BLOCKED = "0x" + "ad" * 32

    @pytest.fixture
    def trust(self, co):
        from connectonion.network.trust import TrustAgent

        (co / "admins.txt").write_text(self.ADMIN_AND_BLOCKED + "\n")
        (co / "blocklist.txt").write_text(self.ADMIN_AND_BLOCKED + "\n")
        return TrustAgent("strict", co_dir=co)

    def test_on_exec(self, trust):
        from connectonion.network.host import server

        ran = []
        with patch.object(server, "exec_handler", lambda *a, **k: ran.append(a) or {"status": "success"}):
            result = server._make_ws_exec(lambda: None, {}, trust)("bash", {}, requester_address=self.ADMIN_AND_BLOCKED)

        assert result["status"] == "error" and "blocked" in result["error"]
        assert ran == []

    def test_everywhere_the_host_names_a_callers_level(self):
        """One function says a caller's level, and it asks blocked first. The three gates use it."""
        import inspect

        from connectonion.network.host import revocation, server

        source = inspect.getsource(server)
        assert source.count("current_trust_level(trust_agent, requester_address)") == 3
        assert "if trust_agent.is_admin(requester_address)" not in source
        assert inspect.getsource(revocation.current_trust_level).index("blocked") < \
            inspect.getsource(revocation.current_trust_level).index("is_admin")


def test_a_change_from_the_terminal_is_recorded_as_the_operators(co):
    from connectonion.cli.commands import trust_commands

    trust_commands.handle_trust_block(LOWER, "spam", co_dir=co)
    trust_commands.handle_trust_unblock(LOWER, co_dir=co)

    rows = [json.loads(row) for row in (co / "approvals.jsonl").read_text().splitlines()]
    assert [(row["tool"], row["who"]) for row in rows] == [("add to blocklist", "local"), ("remove from blocklist", "local")]


def test_adding_what_a_wildcard_already_covers_adds_no_line(co):
    (co / "whitelist.txt").write_text("# staff\n0xab*\n")

    tools.promote_to_whitelist(LOWER, co)

    assert (co / "whitelist.txt").read_text() == "# staff\n0xab*\n"
