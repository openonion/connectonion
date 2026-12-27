# Forty-three jobs for one connection

*2026-12-26*

This week we opened dozens of pull requests that each add one small thing to `co`: a printer, a tide table, a Stream Deck. Each touches five or six files, and each started 43 jobs on GitHub. They ran the whole suite on three Pythons, plus Windows and macOS, and took 7 to 10 minutes to say yes.

We looked at the last 200 pull request runs that ended red. In 56 of them no test had failed at all. A security notice had been published that morning about a package the pull request never touched, and every open pull request went red at once. Of the 79 runs where a test did fail, 69 failed on all three Pythons. The Windows and macOS jobs were never the only ones to object.

So a pull request now runs the tests that belong to the files it changes. We first tried to follow Python's imports to find them. That picked half the suite for almost everything, because the command line imports every command, and it still missed the pages, since a style sheet is imported by nobody. A plainer rule did better: a test belongs to a file when it says the file's name. `gdrive_commands.py` gets every test that mentions gdrive. REM gets all of its own tests whichever of its files changed. The core, the network code and anything the rule doesn't recognise still get everything.

We replayed the rule over 74 of those failures. In 64 it picks every test file that had failed. The other ten had nothing to do with their pull request: six were one handoff test that broke for everybody on the same two days.

We tried it on two small changes. A line in the Google Drive command started 14 jobs, a line in REM started 8, and both answered in under 4 minutes. The longest job in the first was one test file, which checks that every tip `co` prints names a real command. It has 2,723 cases, and each one built the whole command tree again to look up a single name. It now builds the tree once, and the file went from about ten minutes of machine time to 15 seconds.

The full suite still runs on `main` after every merge, on all three Pythons and all three systems, and a release still refuses a commit without it. A mistake the short run lets through is found one merge later, before anything ships.

```bash
python scripts/ci_test_plan.py main HEAD   # what will my branch run?
```
