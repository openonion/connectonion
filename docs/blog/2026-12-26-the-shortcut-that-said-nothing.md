# The shortcut that said nothing

*2026-12-26*

Plenty of Mac apps offer their actions in Apple's Shortcuts app and give a program no other way in. macOS ships a command that runs a saved shortcut, `shortcuts run`, so one small wrapper reaches all of those apps at once.

Apple's guide says that the command ends with 0 on success and 1 on an error. Trusting that number looked like enough.

Then we read a thread on Apple's developer forum about macOS 13.2. Someone's app had stopped getting files from its shortcuts. An Apple engineer took Full Disk Access away from Terminal, ran the same command by hand, and got nothing: no error and no file. An agent that trusts such a run tells its user the picture is resized, and there is no picture.

So `co shortcuts run` looks for the file afterwards. When it is missing, the command fails and names the two usual reasons: the shortcut does not end with an action that gives a file, or the app that runs `co` lacks that permission.

```bash
co shortcuts run "Resize image" --input photo.png --output small.png --yes
```

Silence has a second form. A shortcut that shows an alert waits for somebody to click, on a screen the agent may not see. `co` stops waiting after two minutes and says that this is the likely reason. It also says that half of the work may already be done, because running it again could do that half twice.

One thing stays out of reach. `co` sees a shortcut's name and nothing of what is inside, so the preview says so, and `shortcuts view` opens it for a person to read.

`co shortcuts` is experimental. If one of yours fails, write to aaron@openonion.ai with the command and what it printed.
