# Ten connectors, and what each one refuses

People kept searching for the same thing with a different name in it: "connect Claude Code to GitLab", "滴答清单 cli", "LINE 連携". This change adds ten small command groups: Cloudflare, GitLab, ClickUp, ServiceNow, Salesforce, Google Analytics 4, LINE, QQ, Anki and TickTick.

None of them has met a real account yet. Every `--help` says "Experimental" in its first word, and says where to report a problem. The tests check the address each command calls and that no write happens without `--yes`.

Writing them was mostly deciding what to leave out.

**ClickUp has no `search`.** The request asked for one. ClickUp's v2 API filters tasks by status, date and assignee, and has no text search. A command that downloaded every page and matched words locally would look like search until a workspace got large.

**TickTick needs a project to create a task.** My first draft said that leaving it out meant the Inbox. The API reference marks the project as required, so the option is required too.

**LINE and QQ are bots.** Someone searching for a QQ connection may hope to read their own chats. The official APIs don't offer that. The setup line says so before you create an app and paste a secret.

**Cloudflare can't tell you what a token may do.** `co cloudflare check` confirms that the token is active. The request wanted its permissions listed, but that endpoint doesn't return them.

I also found a small leak while testing QQ. When a service echoes your token in an error, we replace it with `[redacted]`. QQ sends its token as `QQBot <token>`, and we only looked for the whole header. An echoed bare token would have been printed. The check now looks for both.
