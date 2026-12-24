"""
Purpose: Sign in to one site with a vault entry, inside the browser daemon, so the value never leaves it
LLM-Note:
  Dependencies: imports from [asyncio, shlex, approvals.py, environment.global_config_dir, vault/{ask,entries,site}.py, rem/vault.py, browser_tools/_async_login.py] | imported by [cli/browser_agent/daemon.py] | tested by [tests/unit/test_vault_fill.py, tests/e2e/test_vault_fill_real_browser.py]
  Data flow: `vault-fill NAME WHY` → entry → is the tab on its site, with a sign-in form? → the owner's dialog → checked again → Keychain → _async_login.sign_in() → what the page is now
  State/Effects: one line in ~/.co/approvals.jsonl per question; types into and submits one form | the value is never in a command, a reply or a file
  Integration: run(daemon, args, session, meta) → (exit code, text) | NOT_ANSWERED is the code `co vault fill` turns into its 3

The daemon does all of it, so the value never travels in a command.
"""

import asyncio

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
    answer = await asyncio.to_thread(ask.ask, site.host(entry.link), entry.account,
                                     meta.get("who") or "", meta.get("purpose") or "", why)
    if answer != ask.YES:
        _record(entry, why, meta, "declined", answer)
    return answer


def _not_filled(answer: str, entry) -> tuple:
    if answer == ask.NO:
        return False, f"The owner said no to {entry.name}. Nothing was filled. Don't try another way."
    if answer == ask.NO_SCREEN:
        return False, ("This Mac can't show the owner a question from here: the browser was started outside their "
                       "login session. Nothing was filled. Next: ask them to run co browser close, "
                       "then co browser status, in their own Terminal")
    return NOT_ANSWERED, (f"no answer yet: the owner didn't answer within {ask.WAIT} seconds. Nothing was filled.\n"
                          "Next: go on with other work, then run the same command again")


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
            with browser._network.leaving_out_bodies(key):
                where = await login.sign_in(browser.page, lambda url: site.same(url, entry.link),
                                            entry.account, secret)
            outcome = "submitted"
        finally:
            _record(entry, why, meta, "done", outcome)
    return f"submitted at {site.host(entry.link)}. The page is now {where}\nThis yes is used up."


def _record(entry, why: str, meta: dict, decision: str, outcome: str) -> None:
    from connectonion.environment import global_config_dir
    approvals.append(global_config_dir(), {
        "path": "vault", "who": "local", "tool": "co vault fill",
        "args": approvals.short({"entry": entry.name, "site": site.host(entry.link),
                                 "agent": meta.get("who") or "", "for": why}),
        "class": "credentials", "decision": decision, "outcome": outcome,
        "reason": None if decision == "done" else outcome,
    })
