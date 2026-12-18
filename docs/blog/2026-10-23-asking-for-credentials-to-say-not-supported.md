---
title: Asking for credentials to say not supported
date: 2026-10-23
description: A CLI verb should refuse unsupported provider capabilities before demanding credentials for that provider.
---

An operator ran `co telegram edit` on a fresh machine where no Telegram bot
token had been set up yet. Instead of learning that editing is not wired up for
the Telegram inbox, the CLI exited with code 3 (`EXIT_CONFIG`) and asked for a
bot token first.

Had the operator stopped what they were doing, created and stored the token,
and run the same command again, the CLI would have reached the second gate and
refused with exit code 1, because the Telegram provider has no `edit`. The
credential check ran ahead of the capability check, turning a fixed fact about
the adapter into a setup errand that could never pay off.

In `listen_commands.py`, `handle_edit`, `handle_delete` and `handle_react` each
started with `_configured(name, sends=True)`, which exits 3 when credentials
are missing, and only then asked whether the provider had `edit`, `revoke` or
`react`. That order made sense while every provider behind these verbs could do
all three, because a missing credential was the only thing between the caller
and the network. Once Telegram, Slack, Feishu and Lark shared the same verbs
without implementing them, the assumption broke.

We swapped the two checks. Each handler now looks the provider up, checks
`getattr(p, "edit", None)` (or `revoke`, or `react`), and only calls
`_configured(name, sends=True, p=p)` when the verb exists. An unsupported verb
exits 1 straight away, names the platform endpoint that would do it and the
next command, whether or not credentials are set. WhatsApp, the one provider
that has all three, goes through exactly the same steps as before. Discord is
not affected: `co discord edit`, `delete` and `react` are its own working
commands.

A parametrized unit test runs `edit`, `delete` and `react` on Telegram, Slack,
Feishu and Lark with no credentials and expects the not-implemented message
and exit code 1.

Asking for a secret that the next check will never use costs the user a trip
and some trust. When what a provider can do is known before any network call,
check it before asking for anything.
