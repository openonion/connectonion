# Projects: `co project`

Experimental. `co project` is how an agent works on a project in REM: it reads where the project stands,
looks up earlier decisions, and records what it did. People see the same projects on REM's pages.

| When | Command | What it does |
|---|---|---|
| Starting a session | `co project show [NAME]` | Prints everything needed to start work, with what needs attention first. |
| Looking for something | `co project find [WORDS]` | Searches projects, tasks, and all of REM's decisions and principles. |
| Recording progress | `co project update < update.json` | Saves one update. The first update for a new name starts the project. |
| Giving access | `co project share NAME --with people/fern.md` | Lets someone read the project, once the owner or their policies say yes. |

All four print JSON. They work on the notebook in `~/.co/rem`; `co project --root DIR` picks another one.
A refusal goes to stderr, says what to change, and ends on the command to run next.

## Start or update a project

`co project update --help` is the form. It lists every field, why it matters, and a filled-in example. It is made
from the [JSON Schema](https://github.com/openonion/connectonion/blob/main/connectonion/rem/project_update.schema.json),
which `co project update --schema` prints.

```bash
co project update <<'JSON'
{
  "project": "projects/kiln.md",
  "at": "2026-12-22T10:15:00Z",
  "who": "codex",
  "text": "Project started. The door still sticks.",
  "set": {"name": "Kiln", "goal": "It fires at 1200 degrees twice in a row."},
  "tasks": [{"title": "Fix the door", "owner": "people/fern.md", "due": "2026-12-29"}]
}
JSON
```

The reply says where the project stands now and what needs attention, each with a next step:

```json
{
  "saved": true,
  "project": "projects/kiln.md",
  "now": {"status": "active", "health": "at_risk", "tasks": "0 of 1 done", "readings": []},
  "attention": [
    {"task": "t-01KD0000000000000000000001", "what": "\"Fix the door\" is due in 7 days.", "do": "Finish it, or send a new date with the reason. To remind people/fern.md, ask the owner of the project first."}
  ],
  "created": [
    {"id": "t-01KD0000000000000000000001", "title": "Fix the door"}
  ]
}
```

- **Send only what changed.** `members`, `resources` and `targets` are the exception: send the whole list, because it
  replaces the old one.
- **Never guess.** For a new project or task, send `"unknown"` for a part you looked for and didn't find. It isn't
  asked for again.
- **An update is saved whole or not at all.** Sending the same one twice changes nothing.
- **`at` is UTC.** The newest value wins, so a time that hasn't happened yet is refused.
- **There is no approval step.** A wrong update is corrected by another one, and the log keeps both.
- **A project can't be `done`** while one of its tasks is `open` or `doing`.

A new decision or principle in an update becomes a page in REM's Decisions or Principles, with who wrote it and from
which source. A decision with the title of an existing one edits that page and keeps the earlier text below it. A
principle that exists is linked, never reworded.

## What `show` prints

Without a name, `show` uses the project whose repository or folder you are in. Anywhere else it lists the active
projects.

`attention` comes first, with at most five items, worked out by fixed rules and no model:

1. A task or the project is late, or due within 7 days.
2. A task is blocked, with the day it was blocked.
3. Someone has waited more than 14 days.
4. A number moved away from its target.
5. Nothing new for 14 days: no update, or no reading for a target.
6. An open task has no owner or no date.

`health` is `off_track`, `at_risk`, `quiet` or `on_track`. It also counts the open GitHub issues and milestones that REM
last read for the project's repositories; nothing is fetched.

The newest ten closed tasks and the newest ten readings of each number are shown. `older` names the command that finds
the rest.

## Look something up

```bash
co project find "guides" --in decisions
co project find "titles" --project harbour-search
co project find --in tasks --status open --owner people/fern.md
co project find --in readings --project harbour-search --since 2026-12-01
co project find t-01KD0000000000000000000001
```

It matches exact text in any case. It finds a linked site, repository or folder by its name or address, and doesn't look
inside it. A task's ID prints that task with its history.

## Let someone read a project

```bash
co project share harbour-search --with people/fern.md
co project share harbour-search --with people/fern.md --stop
```

Being a member gives nobody access; it only says who is involved. `--with` takes a page of `people`, `orgs`, `agents` or
`devices` that REM has. The agent that runs `share` doesn't decide. In this order:

1. **Code refuses** someone who is blocked, or whose [policy](../rem-policy.md) has a `never` line that names the project.
2. **The Trust Agent** answers when one of the owner's written policies covers the case. It has to quote the rule. This needs
   [`trust_model:`](../network/host-config.md#trust-agent) in `host.yaml`; without it the owner is asked.
3. **The owner is asked once**, as a card on their To Do. The reply says so, and the agent goes on with other work. The yes
   takes effect at once. Without an answer in 24 hours it is a no, and `share` can ask again.

An owner's no stands. `--stop` clears it, and also takes away access that was given or withdraws a waiting question. It
only narrows, so it asks nobody.

When the answer is yes, the reply has `they_see`: the project as this reader may see it. It is worked out again each
time, and leaves out:

- updates marked `sensitive`, and the tasks they touched
- anything a `never` line for this reader, or one of the owner's red lines, names
- the path and device of a local folder, which is only named
- who asked for a task, its sources and notes, and the text of decisions and principles

**Nothing is sent.** Pass on `they_see` yourself, under the usual rules for a message. Someone else's agent can't fetch it
from your Host yet.

The access is an entry in the project's own policy file, `projects/<name>.policy.md`, under `flow.open`. It counts only
while the flow record holds the yes behind it, so a line added by hand opens nothing. `co project show` lists the readers
as `shared_with`.

## Where it is saved

Two tables in the notebook's `notebook.db`: `project_updates` is the log and only grows, and `projects` holds the
current state, worked out from the log. A project's tasks are [REM's own tasks](../rem-task-records.md), so they have to
be in `notebook.db` too. A notebook with no task files starts there by itself. One that has them is left alone until you
run `co rem task migrate --sqlite --write`, and `update` says so.

Not there yet: existing project pages are not converted, REM's screens don't show projects started here, and other
people's devices can't read a shared project from yours.
