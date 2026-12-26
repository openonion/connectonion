# co shortcuts

List the shortcuts in Apple's Shortcuts app on this Mac, and run one with files in and a file out. Many Mac apps offer actions there and nowhere else.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co shortcuts list                                                     # names and folders
co shortcuts run "Resize image" --input photo.png --output small.png  # show what would run
co shortcuts run "Resize image" --input photo.png --output small.png --yes
echo "Buy milk" | co shortcuts run "Add to my list" --input - --yes   # hand in text
```

## Setup

None on a Mac with macOS 12 or later: `co` uses the `shortcuts` program that macOS ships. Make your shortcuts in the Shortcuts app. To take files or text, a shortcut has to use *Shortcut Input*. To give a file back, end it with *Stop and Output* or with an action that gives a file.

If a file does not arrive, the app that runs `co` (Terminal, iTerm, your editor) may need Full Disk Access, in System Settings > Privacy & Security.

## What each prints

- `list`: `{"shortcuts": [{"name": "Resize image", "folder": "Work"}]}`. A shortcut outside your own folders has `"folder": null`.
- `run` without `--yes`: the shortcut, the full paths, the time limit, and a reminder that `co` cannot see what is inside. `shortcuts view "Resize image"` opens it in the app.
- `run --yes`: `{"ran": "Resize image", "saved": "/…/small.png", "bytes": 18230}`, or `"text"` when there is no `--output`.

## Limits

- `co` cannot see or undo what a shortcut does.
- A shortcut that shows an alert or asks a question waits for a person at the Mac. After `--timeout` seconds (120 by default) `co` stops waiting and says so. The shortcut may have done part of its work, and may go on.
- No file is ever replaced: `--output` has to be new.
- Making, changing, sharing and signing shortcuts stay in Apple's app.

Sources: [run shortcuts from the command line](https://support.apple.com/guide/shortcuts-mac/apd455c82f02/mac), [Full Disk Access and the shortcuts program](https://developer.apple.com/forums/thread/724134). Issue [#4214](https://github.com/openonion/connectonion/issues/4214).
