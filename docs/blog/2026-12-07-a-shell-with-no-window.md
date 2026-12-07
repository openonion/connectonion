---
description: From a tmux shell started outside the Mac's login session, co browser died with a bare TargetClosedError and advice that did not fit. launchd already knew the shell had no window session. Now the error says so and names --headless.
tags: [Browser, macOS, Agents]
---

# A shell with no window

An agent needed a browser to upload a PDF to a partner's SharePoint folder.
`co browser` failed on both engines, the paid one and the installed Chrome,
with the same line:

```
TargetClosedError: BrowserType.launch_persistent_context: Target page, context or browser has been closed
```

The first guess was the agent's sandbox. It was not: the launch failed the same
way with the sandbox off. The agent's shell lived in a tmux server started
outside the Mac's login session. launchd names that session `Background`:

```
$ launchctl managername
Background
```

A Chrome with a window cannot reach the window server from there, so its helper
processes give up (`Connection to notification center invalid`,
`Mach rendezvous failed`). `--headless` works from the same shell.

Now, when a launch with a window fails on macOS, `co browser` asks launchd which
session it is in. When the answer is not `Aqua`, it says:

```
This shell has no window session (launchctl managername: Background; a tmux, ssh or
launchd shell started outside the login window), so a browser with a window cannot
open here. That is the shell, not a co browser bug.
Next: co browser close && co browser --headless <command>, or run co browser from a
Terminal window.
```

A headless launch that fails is never told to go headless. The general macOS
advice now mentions `--headless` too.
