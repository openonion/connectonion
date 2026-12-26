# co highlevel

Find a contact in HighLevel, see which deals are waiting, and leave a note. Zapier lists HighLevel as LeadConnector.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co highlevel contacts "Lee"                        # by name, email or phone number
co highlevel deals --stage "Proposal sent"         # open deals in that stage, the newest first
co highlevel deals --status won -n 50
co highlevel note CONTACT_ID "Asked for a March start"
co highlevel note CONTACT_ID "Asked for a March start" --yes
```

## Setup

In the sub-account, open Settings > Private Integrations, create one, and choose these scopes:

| Command | Scope |
|---|---|
| `contacts` | `contacts.readonly` |
| `deals` | `opportunities.readonly` |
| `note` | `contacts.readonly` and `notes.write` |

Copy the token right away, because HighLevel shows it once. Then save it:

```bash
co env set HIGHLEVEL_TOKEN <token> --secret
```

The token belongs to one sub-account, and `co highlevel` sees only that one. A token of the agency does not work. You can add a scope later without a new token.

## What it prints

- `contacts` searches the fields that your sub-account marks as searchable. `do_not_contact` is `true` when HighLevel has the person on Do Not Disturb for every channel.
- `deals` shows open deals unless you give `--status`. A lost deal keeps its stage in HighLevel, so `--status all` can show deals in "Proposal sent" that nobody is waiting for.
- `--stage` takes the stage's name. When several pipelines have a stage with that name, you get the deals of all of them, each with its pipeline.
- `value` has no currency, because HighLevel sends none.
- `total` counts every match. When it is more than what you see, a note says so.

## Before you add a note

`note` shows the contact's name and prints a preview until you add `--yes`. In HighLevel, a new note can start a workflow, and a workflow can email or text the contact. Everyone who can open the contact can read the note. HighLevel accepts HTML in a note, so `<b>` makes text bold.

## Not included

Changing contacts or deals, sending messages, and deleting a note. Do these in HighLevel.

Issue: [#4231](https://github.com/openonion/connectonion/issues/4231). Sources: [HighLevel's OpenAPI files](https://github.com/GoHighLevel/highlevel-api-docs), [Private Integrations](https://marketplace.gohighlevel.com/docs/Authorization/PrivateIntegrationsToken/), [the Note Added trigger](https://help.gohighlevel.com/support/solutions/articles/155000003248-workflow-trigger-note-added).
