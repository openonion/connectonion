"""
Purpose: Sign in to one site with a vault entry, inside the browser daemon, so the value never leaves it
LLM-Note:
  Dependencies: imports from [asyncio, shlex, approvals.py, environment.global_config_dir, vault/{ask,entries,site}.py, rem/vault.py, browser_tools/_async_login.py] | imported by [cli/browser_agent/daemon.py] | tested by [tests/unit/test_vault_fill.py, tests/e2e/test_vault_fill_real_browser.py]
  Data flow: `vault-fill NAME WHY` → entry → is the tab on its site, with a sign-in form? → the owner's phone → checked again → Keychain → _async_login.sign_in() → what the page is now
  State/Effects: one line in ~/.co/approvals.jsonl for each time it was tried; types into and submits one form | the value is never in a command, a reply or a file
  Integration: run(daemon, args, session, meta) → (exit code, text) | NOT_ANSWERED is the code `co vault fill` turns into its 3

The daemon does all of it, so the value never travels in a command.
"""

import asyncio
import subprocess

from connectonion import approvals
from connectonion.useful_tools.browser_tools import _async_login as login
from connectonion.vault import ask, entries, site
from connectonion.vault.entries import VaultError

VERB = "vault-fill"
NOT_ANSWERED = 8
OWN_BROWSER_ONLY = "co vault fill works in the owner's own browser only, not in one that serves other people."


async def run(browser, args: list[str], meta: dict) -> tuple:
    if len(args) != 2:
        return 2, 'usage: co vault fill <name> -t <tab> --for "<why>"'
    name, why = args
    try:
        entry = await asyncio.to_thread(entries.get, name)
        await _look(browser, entry)
        answer = await _asked(entry, why, meta)
        if answer != ask.YES:
            return _not_filled(answer, entry)
        return True, await _fill(browser, entry, meta, why)
    except (VaultError, login.LoginError) as error:
        return False, str(error)


def _check(url: str, entry) -> None:
    if site.site(entry.link) is None:
        raise VaultError(f"{entry.name} has no https site saved with it, so there is nothing to check the page against. "
                         "Next: co vault find <site>")
    if not site.same(url, entry.link):
        raise VaultError(f"This tab is on {site.host(url) or 'a page that is not https'}. {entry.name} is for "
                         f"{site.host(entry.link)}. Nothing was filled, and the owner was not asked.")


async def _look(browser, entry) -> None:
    """Refuse a wrong page before anybody is asked."""
    async with browser._tab_operation():
        if browser.page is None:
            raise VaultError("The browser is not open. Next: co browser -t <tab> go_to <the sign-in page>")
        _check(browser.page.url, entry)
        await login.look(browser.page, lambda url: site.same(url, entry.link), entry.account)


async def _asked(entry, why: str, meta: dict) -> str:
    # The phone's answer is a line of its own in the record, with the phone's name.
    return await asyncio.to_thread(ask.ask, site.host(entry.link), entry.account,
                                   meta.get("who") or "", why)


def _not_filled(answer: str, entry) -> tuple:
    if answer == ask.NO:
        return False, f"The owner said no to {entry.name}. Nothing was filled. Don't try another way."
    if answer == ask.NO_PHONE:
        return False, ("The owner says yes on their phone, and none is paired. Nothing was filled. "
                       "Next: ask them to run co trust phone --global and scan the code with OpenOnion Auth")
    if answer == ask.NOT_SHOWN:
        return NOT_ANSWERED, ("no answer yet: the question has not reached the owner's phone. Nothing was filled. It "
                              "stays open for ten minutes.\nNext: ask the owner to open OpenOnion Auth, with co ai "
                              "running on this computer, then run the same command again")
    return NOT_ANSWERED, ("no answer yet: the question is on the owner's phone. Nothing was filled. It stays open for "
                          "ten minutes.\nNext: go on with other work, then run the same command again")


async def _fill(browser, entry, meta: dict, why: str) -> str:
    from connectonion.rem import vault
    from connectonion.rem.files import RemError

    key = browser._bound_session_key()
    outcome = "failed"
    async with browser._tab_operation():
        try:
            _check(browser.page.url, entry)  # the page may have moved while the owner was reading
            try:
                secret = await asyncio.to_thread(vault.get, entry.name)
            except RemError as error:
                raise VaultError(f"{error}. Nothing was filled.") from None
            except subprocess.TimeoutExpired:
                raise VaultError("The Keychain didn't give the password: it may be locked and waiting on the "
                                 "computer. Nothing was filled, and this yes is used up.") from None
            with browser._network.leaving_out_bodies(key):
                where = await login.sign_in(browser.page, lambda url: site.same(url, entry.link),
                                            entry.account, secret)
            outcome = "submitted"
        finally:
            _record(entry, why, meta, outcome)
    return f"submitted at {site.host(entry.link)}. The page is now {where}\nThis yes is used up."


def _record(entry, why: str, meta: dict, outcome: str) -> None:
    from connectonion.environment import global_config_dir
    approvals.append(global_config_dir(), {
        "path": "vault", "who": "local", "tool": "co vault fill",
        "args": approvals.short({"entry": entry.name, "site": site.host(entry.link),
                                 "agent": meta.get("who") or "", "for": why}),
        "class": "credentials", "decision": "done", "outcome": outcome,
    })
