# Nightly briefings for a verified agent

This preview shares public project updates with a specific trusted Host. The owner approves the address and topics in Today before any delivery. There is no mail or chat fallback. Each side needs its own REM notebook with SQLite Tasks enabled and a verified policy identity for the other Host at contact level or above.

## Connect two notebooks

Run commands from the project that owns the Host identity. If a notebook still uses Markdown Tasks, read [the migration guide](rem-task-records.md) before enabling SQLite.

On the sender, set the project's public sharing choice to automatic in the reader. Only include updates that may be made public. Example project content follows.

```markdown
## Facts
- Tags: product
- [public] The release candidate is ready for review. [1]

## Sources
[1] Public release announcement
```

Request approval for this recipient. Use the full agent address for each variable below.

```sh
co rem fleet briefing propose --peer "$RECIPIENT" --topic product
co rem fleet briefing status
```

Open Today and choose **Enable nightly** or **Do not send**. A decline sticks. To change the decision, stop the rule and propose it again. Changing topics requires a fresh decision. Repeat `--topic` to include additional tags. Every tag on a page must be covered. A recipient's blocked, never or ask-first policy can still withhold an update.

On the receiving computer, opt into importing this sender's files as external sources.

```sh
co rem fleet briefing follow --peer "$SENDER"
co rem fleet briefing inbox
```

The first completed scheduled round of each notebook-local day exchanges updates. Delivery failures can retry on the next day or in a manual run. To do this immediately, run `co rem fleet briefing run` on the sender, then on the receiver. This command delivers approved updates. The recipient Host must be reachable directly. A sealed file in its inbox counts as delivered. The receiver checks the file against its receipt and signature before adding each new item to its local capture queue for the next round.

## Stop and inspect

Use `co rem fleet briefing stop --peer "$RECIPIENT"` to suspend sending and `co rem fleet briefing unfollow --peer "$SENDER"` to stop importing. Already delivered information stays with its recipient. Status shows confirmed item counts and the most recent delivery outcome.

The SQLite ledger records hashes after the Host acknowledges storage. If a receipt is lost, another file may arrive. The receiver stores each normalized item once per sender. Only cited, single-line public bullets under Facts or Where it stands qualify. Keep sensitive material out of public bullets. Keyword filters cannot reliably detect private content in prose. This preview excludes private topics, inferred authorizations, automatic corrections, Bot transcripts and general-purpose chat channels.
