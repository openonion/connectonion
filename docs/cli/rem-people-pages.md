# People, recent correspondents first, and the four-run day (#1943, stage 3)

Since #1942, investigating a person no longer digests all of their mail: our
code gathers it, writes it to evidence files with an index, and one turn
searches those files for what the page needs (#1850). This stage decides
**who** is investigated next, **over which window**, and **when** the daily
round does it. Before it, the busiest person came first and was read over the
full 150 days every time, so the round's top pages never fit a day's calls
(#1723).

## Commands

```sh
co rem investigate people --list                      # the order and the cost; nothing read or spent
co rem investigate people                             # the next 5, last 14 days first
co rem investigate people --limit 1                   # just the most recent correspondent
co rem investigate people --recent-days 7 --limit 0   # everyone written to this week
```

`co rem investigate people` is the command it always was; its order and
windows changed. It states the cost first — one model call a person, the mail
the map counted for the full investigations, how many are updates, and what
one full investigation measured on this machine — then investigates one person
after another. It stops starting people at the weekly Codex budget, at this
run's `--budget`, or at the floor kept for your own work, and ends by saying
how many people are left. `projects`, `orgs`, `skills` and `all` keep their
order (most mail or sessions first). A single page and `me` are unchanged.

## Order

People the owner wrote to at least once come first, then people who wrote
more than once and were never answered, then one-mail contacts (#1974). Within
each, the last `--recent-days` (default 14) first, then by the map's mail count
decayed by the weeks since the last mail. Left out: the owner (`investigate me`,
listed first while never investigated), addresses that may be the owner's,
automated senders, and vendors whose domain also sends notices. The overview
`co rem investigate` and `people --list` read the same queue. Counts are the
map's, a floor for what the 150-day read finds; see
[rem-investigation-correctness.md](rem-investigation-correctness.md).

## New correspondents

Every scheduled round checks new mail metadata for correspondents without a
page. Mail both ways, two mails sent by the owner, or three inbound mails
qualify. Existing service and notice filters still apply. Generic addresses
such as `hello@`, `info@`, `team@`, `support@` and `updates@` can belong to people;
REM reads their mail rather than discarding it by address alone.

Qualified correspondents get a stub and a row in `.state/map.json`, then enter
the existing people queue in priority order. Counts below the threshold carry
forward across rounds. Mail from a merged-away address updates the kept page.

## One person, two pages (#2724)

The map makes a page per address, so someone who writes from two addresses,
or under a nickname, can end up on two pages. Code only finds pairs that look
alike: a name or alias in common, one name inside the other (Robin, Robin Hale),
or a page whose Email line lists the address another page was made from. A
model then reads both pages and each one's own mail with the `rem-same-person`
Skill and answers yes or no. Yes folds the less written page into the more
written one (archived, aliased, links rewritten); no keeps both, with the
reason and what the shared address is (their own, an assistant's, a shared
mailbox ...) in `.state/same-person.json`, so a pair is asked once; a judgement that fails is asked again the next day, after the pairs behind it. One exception (#3537): a no given while the pair shared only a name is asked once more when one page later lists the address the other was made from, and that answer is final. An address counts for the page it was folded into, not the archived page `map.json` first gave it to. The daily
round judges up to ten pairs involving an uninvestigated page before its
investigation jobs. After a merge, the native round retargets the queued job
to the kept page and removes duplicate jobs. Written-page pairs keep their
later slot (up to two in-process, three native). In-process judgements appear
as a `same-person` run in `co rem logs --usage`; all judgements count against
the day's calls and the week's budget floor.

A sync batch about a name hands its material to the investigated page that holds that name, not also to a never-investigated page found by that same name alone: a chat stub titled with a first name was given a colleague's mail, copied her page and showed her twice in People (#3537). A stub stays a lead when the batch carries its own address, handle or phone: that is its own chat, about someone else who shares the first name.

A yes merges only when `address_role` is `their own`. A yes describing a
delegate, shared mailbox, team inbox or unclear role is recorded as no.

## Windows: only what is new

| The person | Mode | Window read |
|---|---|---|
| Never investigated, or investigated but still unfinished and not in the last 7 days, with nothing newer | full | 150 days (`--days`) |
| Mail arrived after the page was last investigated | update | the days since that investigation |
| Investigated since their last mail | — | not in the queue |

"Last investigated" is the exact time this stage started that person's
investigation (`.state/people/investigated.json`), or, for a page investigated
another way, the date on its status line. So mail that arrives later the same
day is still new.

## What is new since the last run

`correspondents_since()` lists each connected mailbox **once** since the
previous run (metadata only: dates, senders, recipients) and matches the
addresses to people pages, instead of searching the server once per person.
The newest date per person goes to `.state/people/activity.json`, the cursor
to `.state/people/refresh.json`; both are owner-only (`0700` directory, `0600`
files) and hold no subject or body. A mailbox that has never been listed keeps
the time it was first due from, so if that first listing fails the next round
starts there and not at the failed round (#3912).

## Where the network is used

Nothing here gives the model the network. Every notebook run is confined
(Codex `--sandbox workspace-write`, no network; Claude Code `acceptEdits`), so
the model cannot call `co gmail` or `co outlook` itself. Everything that needs
the network is our code, before the model: the listing above, and the
investigation's gather — the private archive `co rem init` saved first, then
the server for mail it lacks, bodies and attachments — which #1942 writes into
the files the one turn searches with `rg`, `sed` and `ls`. Giving the run the
network would reopen what the confinement closed (`runner.harness_flags`); it
is not proposed.

## The daily round: four runs, two jobs (#1723)

Each scheduled run maintains first, as before. Then:

- **The first run of the local day finishes unfinished pages,** people,
  projects and organisations together, **most recent activity first,** within
  a reserved share of the day's calls (8). A person is one investigation over
  their window. A project or organisation takes the rest of the share and
  ends the portion, as before.
- **Every later run follows what is new:** the people the listing found with
  mail since the previous run (each read over only the days since their last
  investigation), and the projects with new messages you typed
  (`co rem projects write`'s path, `write_pages(since=…)`: an update from the
  new messages, or a first write only for a project active since the last
  run). At most 5 pages, one call each, within the day's call cap. A run with
  nothing new calls no model and says `nothing_new`.
- **Your own page, once a day (#2720):** the first later run of a day whose
  page was last read before today runs `investigate me` over the days since
  then, ahead of everyone else. It is marked tried before it starts, so a
  refused or failed reading waits until tomorrow rather than every run.

Both stop starting pages at the weekly budget or the 70% floor, and both record
in `co rem logs` how many pages are left. Which run is which is decided by what
already ran today, not by the clock, so a machine asleep at the first slot
still gets its unfinished portion from whichever run comes first. The schedule
has six times by default; the first is the unfinished portion and the other
five follow new material, which costs nothing when nothing arrived.

## Measured

One real run on 2026-09-30, on this machine, against a temporary notebook
holding one fresh page for the owner's busiest recent correspondent, the same
person as #1850's baseline (157 mails in the 90-day map). Runner Codex,
`gpt-6-luna`, `co rem investigate people --limit 1` (a full investigation,
150 days), after #1942.

| | Before (#1850 / #1884, digest path) | This run (#1942's evidence files) |
|---|---|---|
| Material | 157 mails, 1.78M characters | 265 mails (129 Outlook, 136 Gmail) with 99 attachments, 2 coding messages; 1.85M characters in 366 files |
| Model calls | 31 (30 digest pieces + 1) | 1 |
| Input tokens | 8.2M | 1.93M (1.76M of them cached) |
| Output tokens | 503k | 56k |
| Time | 3 h 24 min | 15 min 3 s, gather included |
| Codex week | did not move off 8% | 25% → 26% |

The accepted page has all 11 sections, 88 citations over 17 sources, and 2
lines left `Unknown` (phone, company). The role on the page appears in only 2
of the 265 mails and was found and cited. No labelled phone number appears in
anything the person wrote in the window, so `Phone: Unknown` is the right
answer. An update for the same person reads only the days since this run.

For comparison, a people-only prototype of this stage (an evidence folder per
person with quoted threads capped at 4,000 characters, and a skill that told
the agent to stop after about 30 tool calls) wrote the same person's page in
0.67M input tokens and 5 min 40 s of model time, with 52 citations. It was
dropped so that there is one investigation path, #1942's; the gap is mostly
the quoted threads and attachments #1942 keeps whole.

### Mail relationship stats

The reader's People table and each person header show a 52-week contact
sparkline and warming/cooling. **More columns** also shows who writes first
and reply times; the header shows all four. The default People order uses
newest indexed mail first, regardless of whether a page has been investigated.
People whose last indexed mail is over 90 days old appear under **Quiet**.
People without indexed mail appear separately; missing history is not inactivity.

These are deterministic recounts of `.state/rem.db`, available immediately
after the existing map/sync refresh. Reading the table recomputes the windows
without a model call, so quiet periods keep aging between syncs. Only mail
between a person's indexed email addresses and an owner mailbox counts
(including To/Cc recipients); third-party messages in the same thread do not.
Multiple matching addresses count a message once per person.

- **Contact**: messages in both directions, in 52 rolling seven-day UTC bins,
  oldest first, through the notebook's current day (UTC midnight boundaries).
- **Who writes first**: the percentage of threads whose first indexed message
  was a direct exchange from them versus you, for threads starting in the
  last 90 days. Threads beginning outside that exchange (for example, with a
  third party) are excluded rather than assigned an inferred initiator.
- **Reply times**: median elapsed time each way across all indexed history.
  A reply is a change of sender direction within a thread, measured from the
  preceding message. Unanswered messages have no reply time. Missing medians
  are shown as a dash.
- **Warming/cooling**: daily message rate in the last 30 days versus the
  preceding 90 days: `(recent * 3 / prior - 1) * 100`. With no prior messages,
  show **New contact** or **No recent mail** instead of inventing a percentage.

Counts describe retained indexed mail, not the entire relationship. Provider
thread IDs are used when available; older mail may use the existing subject
and correspondent fallback. Partial history can miss a thread's real start.
