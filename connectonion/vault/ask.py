"""
Purpose: Ask the owner, where the agent that asks can't answer for them: a dialog on this Mac's screen
LLM-Note:
  Dependencies: imports from [subprocess, sys] | imported by [cli/browser_agent/vault_fill.py] | tested by [tests/unit/test_vault_ask.py]
  Data flow: ask(site, account, agent, purpose, why) → osascript `display dialog` → YES, NO, NO_ANSWER or NO_SCREEN
  State/Effects: shows one dialog for at most WAIT seconds; No is the default button
  Integration: OpenOnion Auth on the owner's phone is meant to answer the same question later

A question printed in the terminal would be answered by the agent, because the terminal is the agent's.
Everything the agent wrote goes in as an argument, never into the script, on one line and in quotes, so it
can't add a line of its own to the question.
"""

import subprocess

YES, NO, NO_ANSWER, NO_SCREEN = "yes", "no", "no answer", "no screen"
WAIT = 75  # seconds; the agent's command has to come back inside its own two minutes
SAID = 200  # characters of the agent's own words that are shown

_DIALOG = (
    "on run argv",
    "set theAnswer to display dialog (item 1 of argv) with title (item 2 of argv) "
    'buttons {"No", "Yes, once"} default button "No" giving up after ((item 3 of argv) as integer)',
    'if gave up of theAnswer then return "no answer"',
    'if button returned of theAnswer is "Yes, once" then return "yes"',
    'return "no"',
    "end run",
)


def _run(args: list[str], timeout: float) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)


RUN = _run  # the one place a process starts, so a test never opens a dialog


def _one_line(text: str, limit: int = 60) -> str:
    text = "".join(c if c.isprintable() else " " for c in text or "")
    text = " ".join(text.split()).replace('"', "'")
    return text if len(text) <= limit else text[:limit - 1] + "…"


def question(site: str, account: str, agent: str, purpose: str, why: str) -> str:
    as_whom = f" as {_one_line(account)}" if account else ""
    return (f"Sign in to {site}{as_whom}?\n\n"
            f'Who: "{_one_line(agent) or "an agent that gave no name"}", working on "{_one_line(purpose)}"\n'
            f'Why: "{_one_line(why, SAID)}" (its own words)\n\n'
            "co fills in the password from your Keychain. The agent never sees it, "
            "and stays signed in on this site afterwards.")


def ask(site: str, account: str, agent: str, purpose: str, why: str) -> str:
    args = ["osascript"]
    for line in _DIALOG:
        args += ["-e", line]
    args += [question(site, account, agent, purpose, why), "co vault", str(WAIT)]
    try:
        done = RUN(args, WAIT + 10)
    except subprocess.TimeoutExpired:
        return NO_ANSWER
    if done.returncode != 0:
        return NO_SCREEN  # a process outside the owner's login session can't show one
    answer = done.stdout.strip()
    return answer if answer in (YES, NO_ANSWER) else NO
