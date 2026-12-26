---
name: connectonion-cli
description: Install, configure and troubleshoot ConnectOnion and its co CLI. Use for “install ConnectOnion”, “get me started with co”, “link bundled skills” or “check my co setup”.
---

# Set up ConnectOnion

ConnectOnion is a CLI-first agent framework. Compose atomic commands by
checking each result before using it in the next step. Start with `co --help`
and inspect `co <command> --help` for the installed version.

If `co` is missing, run `pip install connectonion` in the user's Python
environment. Verify with `co --help` and `co doctor`. For a diagnostic
request, report the failing check without changing the setup. Never print keys.

## Choose the scope

- **Machine setup** — Global `co init` configures identity and credentials,
  links bundled skills and refreshes the command index. It starts the background
  Host and builds the first REM notebook in the foreground without prompting.
  Explain that REM reads local coding sessions and connected mailboxes, schedules
  upkeep and can spend model credits. Future mailboxes join automatically.
  Get approval for these effects before running it.
- **Skip services** — Use `co init --no-host` to skip the Host or
  `co init --no-rem` to skip REM setup. Combine them as
  `co init --no-host --no-rem` for credentials and skills alone.
- **Project setup** — Only when requested, run `co init ./` in the chosen
  directory. Check `co init --help` before adding a template.
- **Skills only** — Use `co skills link` to create symlinks for bundled skills
  in `~/.claude/skills` and `~/.codex/skills`. Verify with `co skills list`.

Run `co doctor` after setup and report what changed and any remaining errors.

[ConnectOnion documentation](https://docs.connectonion.com)
