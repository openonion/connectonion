# co zapier

Find and run one action in any app that Zapier connects. Use it when `co` has no command of its own for the app.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co zapier apps "typeform"                    # find an app and its slug
co zapier actions slack                      # what it can do; each marked reads or acts
co zapier show slack write channel_message   # that action's inputs, as JSON Schema
co zapier connections slack                  # your accounts already connected
co zapier connect slack                      # a link for a person to sign in to the app
co zapier run slack write channel_message '{"channel": "#general", "text": "Hi"}' --connection 123456
```

The last command prints a preview. The same command with `--yes` runs it.

## Setup

```bash
npm install -g @zapier/zapier-sdk-cli   # 0.88.0 or later, Node 20+
zapier-sdk login                        # your own Zapier account
```

Zapier's CLI keeps the login. On a server, create client credentials in Zapier and save them instead:

```bash
co env set ZAPIER_CREDENTIALS_CLIENT_ID <id> --secret
co env set ZAPIER_CREDENTIALS_CLIENT_SECRET <secret> --secret
```

## What runs at once and what waits

| Action type | What `run` does |
|---|---|
| `read`, `read_bulk`, `search` | runs at once |
| every other type, including `search_or_write` | prints a preview until you add `--yes` |

The preview shows Zapier's own title and description of the action, the account it acts in and the exact inputs, and says that `co` cannot undo it. That is for the agent to judge: go on with `--yes`, or ask its user first. `co` never asks a person itself.

`search_or_write` waits because it creates the record when the search finds none. A type that Zapier adds later waits too.

Inputs are one JSON object: an argument, `--input-file inputs.json`, or `--input-file -` for stdin.

## When you never saw the result

Before a run that acts, `co` prints a key on stderr. If the answer never arrives, repeat the same command with that key:

```bash
co zapier run slack write channel_message '{"text": "Hi"}' --connection 123456 --key <key> --yes
```

For 72 hours Zapier answers a repeated key with the first run instead of starting a second one. It does so even when the inputs differ, so leave `--key` out for new inputs.

## What it costs

A successful run uses 1 Zapier task, reads included. A read that spans pages uses 1 for each page, so `run` asks for one page (`--limit`, 50 by default) and `--cursor` continues from `nextCursor`. The other five commands use no tasks.

`co gmail`, `co slack`, `co notion` and the rest of `co`'s own commands use no Zapier tasks, so look there first.

Everyone uses their own Zapier account. `co` does not include Zapier's CLI, and Zapier's terms do not allow offering it as a hosted service to other people.

## When something fails

Zapier's own answer is printed unchanged, followed by one `Next:` command: install the CLI, sign in, connect an account, or check the action's inputs. If Zapier needs a person to approve the action, its link appears on stderr while the command waits.

Not included: building Zaps, Zapier Tables, Zapier agents, and listening for events.

Sources: [CLI reference](https://docs.zapier.com/sdk/cli-reference), [billing](https://docs.zapier.com/zaps/how-zaps-and-the-zapier-sdk-are-billed), [terms](https://zapier.com/terms).
