# co github — GitHub activity as a read-only inbox

> **Experimental.** Not yet tested against a real account; report problems at
> https://github.com/openonion/connectonion/issues. Nothing in `co github`
> writes to GitHub.

`co github` turns the repositories you name into the same local inbox the chat
listeners use (`~/.co/inbox/github/`), so an agent, a script or `co host` can
pick up new issues, pull requests, comments and reviews one at a time. It also
has three quick reads that pass `gh`'s JSON through unchanged.

It uses the GitHub CLI's own login. co never reads, copies or stores a token:
every request is `gh api --method GET …` or a `gh issue` / `gh pr` read, run
as an argument list, never through a shell.

```bash
gh auth login                                  # once, if gh is not signed in
co github watch openonion/connectonion         # name a repository
co github check                                # gh login, repository access, listener, queue
co github listen                               # foreground; or let receive start one
```

In another terminal:

```bash
co github receive --timeout 60                 # one JSON record, taken from the queue
co github done <message-id>                    # finished with it
```

## Quick reads

```bash
co github issues openonion/connectonion                    # open issues, newest first
co github issues openonion/connectonion --state all -n 50
co github pulls openonion/connectonion --state merged
co github issue openonion/connectonion 2147                # body and comments
```

Each prints what `gh` prints with `--json` (issues and pulls: number, title,
url, state, author, labels, updatedAt; one issue adds body, comments and
createdAt). gh's exit code and error message are kept. The repository is
checked as `OWNER/REPO` before it reaches `gh`.

## The watch list

```bash
co github watch openonion/connectonion --interval 300
co github watch openonion/connectonion --since 2026-12-01T00:00:00Z
co github watches                              # JSON: host, repos, interval, backfills, checkpoints
co github unwatch openonion/connectonion
```

The list lives in `~/.co/inbox/github/config.json` (`CO_INBOX_HOME` moves the
whole inbox root). Only repositories you name are read. A running listener
picks up a change at its next scan.

- **Interval**: 60 seconds by default and never shorter; one value for every
  watched repository.
- **First scan**: starts from the moment the repository was first watched and
  skips older history. Its start is recorded before anything is read, so a
  first scan that dies still collects what happened meanwhile.
- **`--since`**: collects that repository's activity since the given time
  (with its timezone), once. The same timestamp again does not rewind the
  cursor; a new one asks for another backfill.
- **GitHub Enterprise**: `gh auth login --hostname github.example.com`, then
  `co github watch OWNER/REPO --host github.example.com`. One inbox reads one
  host; unwatch its repositories before changing it.

## What a record looks like

Every record is the usual inbox message plus an `event` object:

```json
{"id": "github.com:openonion/connectonion:issue:2161234567:4f1c2a9be07d35c86a10",
 "chat": "openonion/connectonion#2147", "sender": "alice",
 "text": "Fix login\n\nOriginal **markdown**", "at": "2026-12-01T10:05:00Z",
 "event": {"host": "github.com", "repo": "openonion/connectonion", "number": 2147,
           "kind": "issue", "action": "created", "resource_id": 2161234567,
           "url": "https://github.com/openonion/connectonion/issues/2147",
           "state": "open", "labels": []}}
```

- `kind`: `issue`, `pull_request`, `issue_comment`, `review_comment` (inline
  on a diff) or `review`.
- `action`: `created`, `updated`, `closed`, `merged` or `submitted` (reviews).
- `chat` is `OWNER/REPO#NUMBER`, so `co github log --chat …` reads one issue's
  history back.
- `text` is the original Markdown: title and body, or the comment's body.
- An update does not say who edited it, so its `sender` is empty rather than
  the issue author's.
- The id is the resource plus a digest of its content, so reading the same
  version again (the overlap between scans, a restart, a replayed backfill)
  delivers nothing twice, while a real edit is a new record.
- `--raw` on `listen` also keeps GitHub's own JSON in `received.jsonl`.

## Running your own program

```bash
co github consume --once cat
co github consume ./route-event.sh
```

The program gets the record's JSON on stdin and `CO_PROVIDER`, `CO_CHAT`,
`CO_THREAD`, `CO_SENDER` and `CO_MSG_ID` in its environment. Its stdout is
printed here and never posted to GitHub (`--no-reply` is always on for
GitHub). Exit 0 finishes the record; any other exit leaves it to come back in
an hour.

The chat inboxes gained `--no-reply` too: `co feishu consume --no-reply …`
runs the same way without answering in the chat. Their default is unchanged.

A Host with `listen: [github]` in `.co/host.yaml` gets the whole JSON record
as the turn's input and keeps the result in its own session store; it sends
nothing back. Treat repository text as task input from whoever wrote it: on a
public repository that is anyone.

## Limits

- **Polling, not webhooks**: a change shows up within one interval. Content
  created and deleted between two scans, intermediate edits, edited review
  bodies and dismissed reviews are not recovered.
- **Reviews** are read every scan for pull requests whose `updated_at` moved
  since the last one (a submitted review normally moves it), and every ten
  minutes for every open pull request as well, so a review that moved no
  timestamp is still found, at most ten minutes late. A review on a closed
  pull request that moved no timestamp is not found. Reading every pull
  request's reviews each minute would spend a large repository's hourly rate
  limit within minutes; on this repository (about 2,100 pull requests, 90
  open) a normal scan is 4 calls and a sweep about 100.
- **Rate limits**: `Retry-After` and the rate-limit reset time are waited out.
  A refused login or a repository `gh` cannot see stops the listener (exit 3,
  with the next command); any other failure is logged and the scan is retried
  with backoff. A repository's checkpoint advances only after every page was
  read and every record delivered.
- **Writes**: none. There is no `send`, `reply`, `edit`, `delete` or `react`.
  Use `gh` yourself for anything you mean to post.
