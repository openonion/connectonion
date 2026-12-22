"""
Purpose: Put the browser tabs of one task in one native tab group, named by the task, one colour per agent
LLM-Note:
  Dependencies: imports from [sys, uuid, pathlib] | imported by [useful_tools/browser_tools/_async_browser.py] | tested by [tests/unit/test_browser_tab_groups.py]
  Data flow: AsyncBrowserCore opens a page → add(context, page, who, purpose) → the page is sent to a one-time about:blank address → the bundled extension finds that tab and groups it → group id kept per (who, purpose)
  State/Effects: moves tabs into groups in a running browser; closes pages a site opened from a tab that is being closed | nothing on disk
  Integration: exposes EXTENSION_ARG for launch and TabGroups.add/close_children | chrome.tabGroups is reachable only from an extension, so a browser that did not load ours has no groups and everything else works the same
  Errors: a grouping failure is printed to the daemon's log and never fails a browser command
"""

import sys
import uuid
from pathlib import Path

EXTENSION_DIR = Path(__file__).parent / "tab_groups_extension"
EXTENSION_ARG = f"--load-extension={EXTENSION_DIR}"
WORKER = "co_tab_groups.js"
# Chrome's own group colours, in the order agents get them. Grey is last: it
# reads as "no group".
COLOURS = ("blue", "green", "orange", "purple", "red", "cyan", "pink", "yellow", "grey")
# A tab strip has room for a few words; the board keeps the whole purpose.
TITLE_LENGTH = 32


def group_title(purpose: str) -> str:
    title = " ".join(purpose.split())
    return title if len(title) <= TITLE_LENGTH else title[: TITLE_LENGTH - 1].rstrip() + "…"


class TabGroups:
    """The groups of one running browser. `key` is co's name for a tab."""

    def __init__(self) -> None:
        self._groups: dict[tuple[str, str], int] = {}
        self._colours: dict[str, str] = {}
        self._tabs: dict[str | None, int] = {}   # co's tab name -> Chrome's tab id
        self._off = False

    def colour(self, who: str) -> str:
        """The next unused colour for a new agent, then around again."""
        return self._colours.setdefault(who, COLOURS[len(self._colours) % len(COLOURS)])

    async def _worker(self, context):
        """Our extension's worker, or None in a browser that did not load it."""
        def ours(worker):
            return worker.url.endswith(f"/{WORKER}")

        if self._off:
            return None
        found = next((worker for worker in context.service_workers if ours(worker)), None)
        if found is not None:
            return found
        try:
            # On a cold start the first page can be ready before the extension is.
            return await context.wait_for_event("serviceworker", ours, timeout=3000)
        except Exception:
            self._off = True     # asked once, not before every tab
            print("tab groups are off: this browser did not load co's extension", file=sys.stderr, flush=True)
            return None

    async def _ask(self, context, call: str, argument: dict):
        """Run one extension function. Grouping is decoration: a browser that
        refuses it (a person is dragging a tab) must not fail the command."""
        worker = await self._worker(context)
        if worker is None:
            return None
        try:
            return await worker.evaluate(f"argument => {call}(argument)", argument)
        except Exception as exc:
            print(f"tab groups: {call} failed: {str(exc).splitlines()[0]}", file=sys.stderr, flush=True)
            return None

    async def add(self, context, page, key: str | None, who: str, purpose: str) -> None:
        """Group a page that was just opened and has not gone anywhere yet."""
        if await self._worker(context) is None:
            return
        marker = f"about:blank#co-{uuid.uuid4().hex}"
        await page.goto(marker)
        placed = await self._ask(context, "coGroupTab", {
            "marker": marker,
            "groupId": self._groups.get((who, purpose)),
            "title": group_title(purpose),
            "color": self.colour(who),
        })
        if placed:
            self._groups[(who, purpose)] = placed["groupId"]
            self._tabs[key] = placed["tabId"]

    async def close_children(self, context, key: str | None) -> None:
        """Close the pages sites opened from this tab, before the tab itself goes."""
        tab = self._tabs.pop(key, None)
        if tab is not None:
            await self._ask(context, "coCloseChildren", {"tabId": tab})
