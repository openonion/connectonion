"""An invented notebook for the places that hold what REM concluded (#3095).

The reader fixture (rem_reader_notebook.py) plus decisions, principles, opportunities, works and a few agent
sessions, in the shapes the skills write: a decision leads with the choice, then `## Why`, `## What it cost`
and `## Sources` (rem-abstract); a principle is its sentence, the reason, "Drawn from:" three decisions and
when to reach for it. Every name, project and quote here is made up.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from connectonion.rem.files import Notebook

import rem_reader_notebook


def _decision(title, lead, why, cost, source, project=""):
    link = f"\n\nProject: [{project.title()}](../projects/{project}.md)" if project else ""
    return f"# {title}\n\n{lead}{link}\n\n## Why\n{why}\n\n## What it cost\n{cost}\n\n## Sources\n- [1] {source}\n"


# title, lead, why, cost, source, the project its page links to
DECISIONS = {
    "storage": ("Where the notebook is stored: Markdown or SQLite",
                "Markdown. Chosen 2026-09-02 and kept on review: “Use Markdown so I can inspect the pages.” [1] SQLite was discussed and not adopted.",
                "Pages have to be readable and fixable without the tool that wrote them. SQLite would have made search cheaper and every other kind of inspection harder.",
                "Search is linear. At 143 pages that is not yet a problem.",
                "codex:s1:347 — owner, 2026-09-07; originating page: `sessions/storage.md`, `## Decisions`.", "harbour"),
    "scheduling-tick": ("Scheduling rides a tick, not a calendar",
                        "A one-minute tick. Decided 2026-09-11 after the calendar trigger skipped a night: “Count the ticks, do not trust the calendar.” [1]",
                        "The calendar API reported the job as scheduled on the night it never ran. A tick that checks the clock cannot report a run it did not make.",
                        "A process has to stay awake. The laptop lid closing stops the tick.",
                        "codex:schedule:12 — owner, 2026-09-11; originating page: `sessions/scheduling.md`, `## Decisions`.", "harbour"),
    "login-from-credential": ("Codex login is read from the credential, not asked of the CLI",
                              "Read the credential file. Chosen 2026-09-14: “The CLI said logged in and the call still failed.” [1]",
                              "The CLI's own status said the login was fine while every request was refused. The credential's expiry is the fact; the status line is a report about it.",
                              "The file's format is not documented and may move.",
                              "codex:login:4 — owner, 2026-09-14; originating page: `sessions/login.md`, `## Decisions`.", "harbour"),
    "isolation-empty-home": ("Codex isolation uses an empty CODEX_HOME",
                             "An empty home directory for each run. Settled 2026-09-19: “Start from nothing and see what it reads.” [1]",
                             "The documented isolation flag still read the shared config. An empty home was measured to read nothing, so it is the one that is trusted.",
                             "Every run pays a cold start of about two seconds.",
                             "codex:isolation:9 — owner, 2026-09-19; originating page: `sessions/login.md`, `## Decisions`.", "lantern"),
    "one-reader-file": ("The reader ships as one HTML file",
                        "One file, no build step. Chosen 2026-08-21: “I want to mail the page to myself and have it open.” [1] A bundled app was rejected.",
                        "A notebook that needs a server to be read is not a notebook. One file opens from mail, from a drive and from a phone.",
                        "The file is large, and every script shares one scope.",
                        "claude:reader:31 — owner, 2026-08-21; originating page: `sessions/storage.md`, `## Decisions`.", "lantern"),
    "pilot-price": ("What the Harbour pilot costs",
                    "A flat fee for the pilot, not per seat. Agreed 2026-09-25: “One number they can approve without a meeting.” [1]",
                    "A per-seat price needed a head count nobody had. A flat fee could be approved by one person in one reply.",
                    "If the pilot grows past forty seats the fee is too low.",
                    "codex:pilot:2 — owner, 2026-09-25; originating page: `sessions/scheduling.md`, `## Decisions`.", "harbour"),
    "night-run-hour": ("When the night run starts",
                       "Three in the morning, local time. The page records no day for this choice; it was already in place. “Never while I am typing.” [1]",
                       "The run rewrites pages, and a page that changes under the reader is worse than a page that is a day old.",
                       "A laptop asleep at three misses the run until it wakes.",
                       "codex:night:7 — owner; originating page: `sessions/scheduling.md`, `## Decisions`.", ""),
    "privacy-default": ("What a shared reader shows by default",
                        "Nothing labelled personal. Chosen 2026-09-28: “If I forget to check, it should have been safe.” [1]",
                        "A default has to be the choice that is safe when nobody thinks about it. Showing everything and trusting a toggle fails the first time it is forgotten.",
                        "The owner sees less of their own notebook until they raise the level.",
                        "claude:privacy:18 — owner, 2026-09-28; originating page: `sessions/login.md`, `## Decisions`.", ""),
}

PRINCIPLES = {
    "measure-the-behaviour": (
        "# Do not trust an API's report of itself; measure the behaviour\n\n"
        "Three times the documented or self-reported answer disagreed with what the system did, and each time the measurement was right.\n\n"
        "Drawn from:\n"
        "- [Scheduling rides a tick, not a calendar](./scheduling-tick.md)\n"
        "- [Codex login is read from the credential, not asked of the CLI](./login-from-credential.md)\n"
        "- [Codex isolation uses an empty CODEX_HOME](./isolation-empty-home.md)\n\n"
        "Reach for it when a check would otherwise be “the API says it is fine”.\n"),
    "readable-without-the-tool": (
        "# What I keep has to be readable without the tool that wrote it\n\n"
        "Each time a format was chosen, the one that could be opened by hand won over the one that was faster.\n\n"
        "Drawn from:\n"
        "- [Where the notebook is stored: Markdown or SQLite](../decisions/storage.md)\n"
        "- [The reader ships as one HTML file](../decisions/one-reader-file.md)\n"
        "- [What a shared reader shows by default](../decisions/privacy-default.md)\n\n"
        "Reach for it when a faster format would need its own viewer.\n"),
    "one-person-can-approve": (
        "# Make the next step something one person can approve alone\n\n"
        "Work stalled whenever a step needed a meeting, and moved the same day when one reply was enough.\n\n"
        "Drawn from:\n"
        "- [What the Harbour pilot costs](../decisions/pilot-price.md)\n"
        "- [When the night run starts](../decisions/night-run-hour.md)\n"
        "- [The reader ships as one HTML file](../decisions/one-reader-file.md)\n"
        "- [Scheduling rides a tick, not a calendar](../decisions/scheduling-tick.md)\n\n"
        "Reach for it when a proposal has more than one approver.\n"),
}


def _dated(title, line, day):
    return f"# {title}\n\n{line}\n\n## Facts\n- Last activity: {day}\n"


def _session(key, title, day, typed, reply, project):
    return (f"# {title}\n\n## Summary\n{reply}\n\n## Facts\n- Date: {day}\n- Agent: Codex\n- Project: [{project.title()}](../projects/{project}.md)\n"
            f"- Folder: /work/{project}\n- Session: {key}\n- Turns: 2\n- Status: completed\n- Ended: 10:40\n\n"
            f"## Decisions\n- “{typed}” (09:12)\n\n## What you typed\n### 09:12\n> {typed}\n\n## Final reply\n> {reply}\n\n"
            f"## Sources\n- codex:{key}:1\n")


def pages(now: datetime) -> dict[str, str]:
    """record -> page text for everything this fixture adds."""
    day = lambda n: (now - timedelta(days=n)).date().isoformat()
    out = {f"decisions/{key}.md": _decision(*row) for key, row in DECISIONS.items()}
    out.update({f"principles/{key}.md": text for key, text in PRINCIPLES.items()})
    out["opportunities/harbour-second-site.md"] = _dated("A second Harbour site", "The pilot's sponsor asked whether the Leeds office could join. Nothing is promised.", day(3))
    out["opportunities/reader-for-teams.md"] = _dated("A reader a team can share", "Two people asked to read the same notebook. A hypothesis, not a plan.", day(12))
    out["opportunities/talk-on-memory.md"] = "# A talk on notebook memory\n\nAn invitation to speak may come in spring; no date and no reply yet.\n"
    out["works/pilot-deck.md"] = _dated("Harbour pilot deck", "Twelve slides that explain the pilot to a sponsor. Kept in the Harbour folder.", day(6))
    out["works/tick-scheduler.md"] = _dated("Tick scheduler", "A forty-line scheduler that counts ticks instead of trusting a calendar.", day(20))
    out["sessions/storage.md"] = _session("storage", "Choose where the notebook is stored", day(24), "Use Markdown so I can inspect the pages.", "Kept Markdown; SQLite stays out.", "harbour")
    out["sessions/scheduling.md"] = _session("scheduling", "Fix the night the schedule skipped", day(20), "Count the ticks, do not trust the calendar.", "The tick scheduler is in and ran three nights.", "harbour")
    out["sessions/login.md"] = _session("login", "Why Codex says logged in and still fails", day(17), "The CLI said logged in and the call still failed.", "Login is now read from the credential's expiry.", "lantern")
    return out


def build(root: Path, now: datetime | None = None, zh: bool = False) -> Path:
    """The reader notebook with the concluded places filled; returns root."""
    now = now or datetime.now(timezone.utc)
    rem_reader_notebook.build(root, now, zh=zh)
    notebook = Notebook(root)
    for record, text in pages(now).items():
        notebook.write(record, text)
    return root
