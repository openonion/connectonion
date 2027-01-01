# Everyday recipes

Finished examples that put commands you already have together. A recipe is one page that your agent reads and follows.

**Experimental:** if a recipe goes wrong, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with what you asked and what happened. Leave your mails and letters out.

```bash
co copy everyday      # into this project, as .co/skills/everyday/
co ai                 # then ask in your own words
```

Claude Code and Codex get it from `co init` or `co skills link`, together with the other skills of `co`.

| Say | What you get | Needs | Recipe |
|---|---|---|---|
| "What do I pay every month?" | a table of subscriptions from your receipts: price, per month, next date, where to cancel | `co auth google`, or `co auth microsoft` for Outlook | [subscriptions.md](../../connectonion/useful_skills/everyday/subscriptions.md) |
| "Make cards from this article." | up to ten new words with meaning and sentence, in your Anki deck | [Anki](https://apps.ankiweb.net) open, with the AnkiConnect add-on | [new-words.md](../../connectonion/useful_skills/everyday/new-words.md) |
| "I got this letter", with a photo | "Pay the water bill by Friday 8 January", and a reminder if you want one | a model that sees pictures; `co auth google` for the reminder | [paper-mail.md](../../connectonion/useful_skills/everyday/paper-mail.md) |

## What a recipe never does

It prepares, and you decide. It does not pay, cancel, sign, answer or send. It keeps ID, card and account numbers out of cards, tasks and events. A letter's bank details never go into a payment: check them with the sender first, by a phone number that is not from that letter.

The mails, the text and the photo that a recipe reads go to the model your agent runs on. If that is not all right for a letter, do not show it.

## Change one, or write your own

The copy in `.co/skills/everyday/` is yours to edit. For a new one, add a page next to the others and a row to the table in `SKILL.md`. Run `co copy everyday --force` to get the original back; it overwrites your changes.

Issue [#4406](https://github.com/openonion/connectonion/issues/4406) lists more recipes to come.
