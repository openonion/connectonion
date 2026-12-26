# co trmnl

Put one short note on a TRMNL e-ink screen: today's plan, the next train, a build that failed.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co trmnl layout --output co-note.zip                     # once: the plugin to import on trmnl.com
co trmnl show "Build failed on main" --title CI --yes    # replaces the note before it
co trmnl show --input-file today.json --yes              # several lines
co trmnl clear --yes                                     # an empty screen
```

`show` and `clear` print a preview until you add `--yes`.

## Setup, once

1. `co trmnl layout --output co-note.zip`
2. On trmnl.com open **Plugins > Private Plugin > Import new** and pick that file. TRMNL adds it to your playlist.
3. Copy the **Webhook URL** from the plugin's settings page and save it:

```bash
co env set TRMNL_WEBHOOK_URL https://trmnl.com/api/custom_plugins/<id> --secret
```

Whoever has this address can write on your screen, so treat it like a password. `co` never prints it.

TRMNL lets an account use private plugins when it has a device with the Developer edition.

If you run TRMNL's own server, [LaraPaper](https://github.com/usetrmnl/larapaper), save that plugin's webhook address instead. To see notes without a device, unzip the file into the `src` folder of a [trmnlp](https://github.com/usetrmnl/trmnlp) project, run `trmnlp serve` and use `http://localhost:4567/webhook`.

## Several lines

```json
{"title": "Today", "lines": ["09:30 dentist", "11:00 plumber", "15:00 school run"]}
```

The title stands at the bottom, next to the time the note was written, so an old note can be seen to be old. `co trmnl show --input-file -` reads the same from stdin, and `co schedule` can run it every morning.

## What fits

The layout is for a whole 800 by 480 screen: about 9 rows of 54 characters, or large letters when the note is 5 rows of 22 or less. A Chinese character counts as two. `co` refuses a longer note, because TRMNL would accept it and cut it off.

Emoji are refused too. They are drawn in colour, and on a black and white screen a green tick vanishes while a red cross stays. Words are clear, and so are plain signs such as ✓ ✗ → ★.

## When it appears

TRMNL draws a note at once, or at the plugin's next refresh when it drew one in the last 15 minutes. The screen shows it the next time it wakes up, so this is no place for something urgent.

TRMNL takes 12 updates an hour, or 30 with TRMNL+. Over that, `co` says to wait 5 minutes, and the screen keeps the note before it.

Sources: [webhooks](https://docs.trmnl.com/go/private-plugins/webhooks), [importing a plugin](https://help.trmnl.com/en/articles/10542599-importing-and-exporting-private-plugins), [private plugins](https://help.trmnl.com/en/articles/9510536-private-plugins). Issue: [#4284](https://github.com/openonion/connectonion/issues/4284).
