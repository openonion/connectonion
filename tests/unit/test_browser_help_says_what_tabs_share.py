"""`co browser --help` says tabs run at the same time and what they share (#2883).

Agents read `-t TAB` as full isolation, then blamed a hung daemon when a paste
waited on another tab's. The tabs do run concurrently now; what they share is
the one clipboard behind a lock, and the help should say both.
"""

from connectonion.cli.commands.browser_commands import USAGE


def test_help_says_tabs_run_together_and_share_the_clipboard():
    assert "Tabs run their commands at the same time" in USAGE
    assert "one clipboard" in USAGE and "co browser status" in USAGE

