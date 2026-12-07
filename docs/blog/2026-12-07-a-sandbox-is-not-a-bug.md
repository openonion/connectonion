---
description: Inside an agent's sandbox, co browser died with a bare TargetClosedError and an invitation to file a bug. Chrome's own stderr already said why. Now the error names the sandbox and the way out.
tags: [Browser, Agents]
---

# A sandbox is not a bug

An agent needed a browser to upload a PDF to a partner's SharePoint folder.
`co browser` failed on both engines, the paid one and the installed Chrome,
with the same line:

```
TargetClosedError: BrowserType.launch_persistent_context: Target page, context or browser has been closed
```

That was followed by advice for a different problem: run it from a desktop
Terminal, not over ssh. It was a desktop Terminal.

The cause was in Chrome's own stderr:

```
Mach rendezvous failed, terminating process
Connection to notification center invalid
```

The shell was the agent's Bash sandbox, and that sandbox blocks the macOS IPC
Chrome's helper processes use to reach the parent. Nothing was wrong with the
browser. It could not start in that place.

Now `co browser` reads the whole launch error and the end of
`~/.co/browser.log` for those two lines. When they are there, it says:

```
The browser cannot start inside this sandbox: Chrome's helper processes were refused
the system IPC they need ("Mach rendezvous failed"). This is the environment, not a
co browser bug, so there is nothing to report.
Next: run `co browser` outside the sandbox — from a normal Terminal, or let your agent
run this one command with its sandbox off.
```

Every other launch failure gets the advice it got before.
