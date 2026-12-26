# Zero tests, and no reason given

*2026-12-26*

On a MacBook with a fresh checkout, someone ran `pytest` and got an import error from deep inside our package. Not one test ran. The real problem was five missing pytest plugins, and nothing on the screen said so.

pytest has a setting for exactly this. We list the plugins our tests lean on, and the same command now answers with one line before it touches any code:

```text
ERROR: Missing required plugins: pytest-asyncio, pytest-cov, pytest-mock, pytest-timeout, pytest-xdist
```

With the plugins installed, three packaging tests still failed on that Mac. They build the wheel and look inside it, and the `build` package was missing from `pip install -e ".[dev]"`. CI installed it by hand, so CI never noticed. It is part of the dev extra now.

The third repair is older. `triage-metadata` asks every pull request which release it is aimed at. Since late November it had asked nobody: each run on a pull request ended in `startup_failure` before its job began. We wrote about that [three days ago](2026-12-23-the-workflow-that-never-started.md), when another workflow had the same trouble, and left this one for later. It now listens to `pull_request`, and on its next pull request it will ask again.
