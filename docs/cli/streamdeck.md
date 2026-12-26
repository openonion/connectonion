# co streamdeck

A key on an Elgato Stream Deck that starts an agent, and shows how its work is going.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co streamdeck plugin co.streamDeckPlugin                          # once: the plugin file for the Stream Deck app
co streamdeck list                                                # the keys, what they start, how the last run ended
co streamdeck bind 3 --run "co ai 'Sort my inbox'" --label Inbox  # preview; --yes applies it
co streamdeck show 3 waiting                                      # working, waiting, done or idle
co streamdeck unbind 3                                            # the key starts nothing
```

## Setup

1. On the computer with the Stream Deck app (7.1 or later, macOS or Windows), run `co streamdeck plugin co.streamDeckPlugin`.
2. Open that file and confirm in the app. This is done once.
3. In the app, drag **ConnectOnion > Start an agent** onto a key. The key shows its number, such as `co 3`: 1 is top left, counting along each row.

`co` only uses keys that hold this action, so no other key changes. The app must stay open. With two decks, key 3 is the third key on both.

## What a press does

The command runs in the folder where you bound it, with the `PATH` of that terminal, and with your rights. Nobody is asked first, so bind only what may run on a press by accident.

| Key | Meaning |
|---|---|
| dark, a triangle | ready |
| blue, three dots | working |
| orange, an exclamation mark | waiting for you |
| green, a check mark | the command ended well |
| red, a cross | the command failed |

The key turns to working, done and failed by itself. For `waiting`, the command says so, and finds its own key in `CO_KEY`:

```bash
co streamdeck show "$CO_KEY" waiting
```

A second press while the command still runs does nothing, and the key flashes a warning. What the command printed is in the file that `list` names under `output`; the next run replaces it.

## An agent that sets up the deck itself

Version 8 of the Stream Deck app has [a server for agents](https://www.elgato.com/us/en/explorer/products/stream-deck/sd-mcp-setup/) built in, on your own computer. It arranges keys, pages and profiles. A connected agent sees all your devices, profiles and plugins, and can change or delete any profile. `co streamdeck` does not use it.

Not included: Logitech devices, dials and touch strips.

Sources: [plugin manifest](https://docs.elgato.com/streamdeck/sdk/references/manifest), [events sent](https://docs.elgato.com/sdk/plugins/events-sent) and [received](https://docs.elgato.com/sdk/plugins/events-received). Issue [#4366](https://github.com/openonion/connectonion/issues/4366).
