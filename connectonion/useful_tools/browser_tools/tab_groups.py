"""
Purpose: Put the browser tabs of one task in one native tab group, named by the task, one colour per agent
LLM-Note:
  Dependencies: imports from [sys, uuid, pathlib] | imported by [useful_tools/browser_tools/_async_browser.py] | tested by [tests/unit/test_browser_tab_groups.py]
  Data flow: AsyncBrowserCore opens a page → add(context, page, who, purpose) → the page goes to a one-time about:blank address → the bundled extension finds that tab and groups it → group id kept per (who, purpose)
  State/Effects: moves tabs into groups in a running browser | nothing on disk
  Integration: exposes WTF_ARGS / SYSTEM_ARGS for launch, load_into_system(context) and TabGroups.add | chrome.tabGroups is reachable only from an extension, so a browser that did not load ours has no groups and everything else works the same
  Errors: a grouping failure is printed to the daemon's log and never fails a browser command
"""

import sys
import uuid
from pathlib import Path

EXTENSION_DIR = Path(__file__).parent / "tab_groups_extension"
WORKER = "co_tab_groups.js"
# The WTF Browser takes the flag. Google Chrome has ignored it since 137 and
# takes an unpacked extension from its driver instead, when started with this.
WTF_ARGS = [f"--load-extension={EXTENSION_DIR}"]
SYSTEM_ARGS = ["--enable-unsafe-extension-debugging"]
# Chrome's own group colours, in the order agents get them. Grey is last: it
# reads as "no group".
COLOURS = ("blue", "green", "orange", "purple", "red", "cyan", "pink", "yellow", "grey")


async def load_into_system(context) -> None:
    """Load the extension into the installed Chrome this driver just started."""
    try:
        session = await context.browser.new_browser_cdp_session()
        await session.send("Extensions.loadUnpacked", {"path": str(EXTENSION_DIR)})
        await session.detach()
    except Exception as exc:
        print(f"tab groups: Chrome did not load co's extension: {str(exc).splitlines()[0]}",
              file=sys.stderr, flush=True)


class TabGroups:
    """The groups of one running browser."""

    def __init__(self) -> None:
        self._groups: dict[tuple[str, str], int] = {}
        self._colours: dict[str, str] = {}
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

    async def add(self, context, page, who: str, purpose: str) -> None:
        """Group a page that was just opened and has not gone anywhere yet."""
        worker = await self._worker(context)
        if worker is None:
            return
        marker = f"about:blank#co-{uuid.uuid4().hex}"
        await page.goto(marker)
        try:
            group = await worker.evaluate("argument => coGroupTab(argument)", {
                "marker": marker,
                "groupId": self._groups.get((who, purpose)),
                "title": " ".join(purpose.split()),
                "color": self.colour(who),
            })
        except Exception as exc:
            # Decoration: Chrome refuses while a person is dragging a tab, and
            # that must not fail the command.
            print(f"tab groups: a tab stayed out of its group: {str(exc).splitlines()[0]}",
                  file=sys.stderr, flush=True)
            return
        if group is not None:
            self._groups[(who, purpose)] = group
