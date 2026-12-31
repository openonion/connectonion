# The window that was the whole screen

*2026-12-25*

We wanted an agent to film its own work. `co browser` can already photograph a web page, but a terminal, a simulator or a design app needed a person to open a recorder and press stop. macOS ships a command that does the recording, `screencapture`, so `co screen` was going to be a thin layer over it.

A screen can show a password or a private message, so filming one window was the part that mattered. `screencapture` has an option for that. We gave it Calculator's window on two of GitHub's Macs and measured the videos.

On macOS 26 the video was 342 by 520 pixels, which is Calculator with its shadow. On macOS 15 it was 1024 by 768. The command had accepted the window, said nothing, and filmed the whole screen. It exited with 0 on both.

So on macOS 15 `co screen` asks for a rectangle instead: the place where the window is when the recording starts. That has a cost. Another window that moves in front gets filmed too, and the command says so when it starts.

```bash
co screen record --window Calculator --output demo.mp4
co screen stop
```

Stopping needed the same care. `screencapture` can take a number of seconds, and when we interrupted such a recording early the video was gone on both systems. Without the number, an interrupt saves the file. A small process now stays behind each recording and keeps the time itself. It ends the video at a limit, 10 minutes by default, or when the agent runs `co screen stop`.

Then we took the permission away. macOS 26 refused to take a picture. macOS 15 returned one, with exit code 0, showing the desktop and none of its windows. `co screen` asks macOS whether it may look before it takes anything, and names the setting to change when the answer is no.

One test now runs these commands on a real Mac for every pull request. It opens Calculator, films it, and compares the shape of the video with the shape of the window.

`co screen` is experimental. If it films the wrong thing, write to aaron@openonion.ai with the command you ran and your macOS version.
