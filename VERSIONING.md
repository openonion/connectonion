# ConnectOnion Versioning Rules

## Version Format
We follow semantic versioning, with PEP 440 pre-release suffixes:
`MAJOR.MINOR.PATCH`, `aN`, `bN`, and `rcN`.

Example: `0.0.2`

## Update Rules

### 1. **PATCH Version (X.Y.Z)**
- Increment by 1 for each release. That is the whole rule.
- It does not roll over. `1.5.9 → 1.5.10 → 1.5.11 → …` for as long as the work
  takes. Two digits are not a problem; a milestone nobody earned is.

### 2. **A whole number is earned, never reached**

`X.Y.0` and `X.0.0` do not arrive because a counter filled up. They are cut,
deliberately, when there is something to say — a body of work that is finished
and has been exercised end to end, not merely merged.

So there is no automatic `0.0.9 → 0.1.0`, and no automatic `0.9.9 → 1.0.0`.
If the next release is not that kind of release, it is another patch.

This rule exists because the alternative was tried. 1.5.9 was followed by a
1.6.0 bump on the mechanical reading — a minor, the version people are meant to
sit on — for a scheduler that had not been tested yet. Testing it immediately
found four bugs, including a weekly job that was silently skipped for a whole
week after any downtime. It shipped as **1.5.10** instead, and 1.6.0 stayed
available for a release that has earned it.

### 3. **What a `X.Y.0` claims**

That the work in it is done being stabilised, and that someone has run it, not
only that its tests pass. While a feature is still being proven it ships in
patch releases; the minor is the statement that it no longer needs to be.

### 4. **MAJOR Version (X.0.0)**
- Reserved for breaking changes, or for a stable release worth naming
- Same rule as any whole number: earned, not reached

The published stable line is 1.9.x. Maintenance fixes for `release/1.7`
must still be forward-ported to `main`. Pre-releases are opt-in and must be
marked as pre-releases on PyPI and GitHub.

## Stable release: 1.8.9

Checked on real accounts, released by the owner's decision. Twenty-three
previews (1.8.9b1–b23) fed it. Unlike 1.8.8 there was no round of strangers
on empty profiles: the owner chose to ship once the feature-complete preview
(b19) and its follow-ups had been used on the owner's own accounts, and to fix
what turns up in 1.9. What was checked live: WhatsApp pictures and files and a
listener restarting itself across upgrades with its flags kept; `co auth
microsoft` and OneNote on a personal outlook.com account (which found #1910 and
three more OneNote bugs, fixed in b20); `co search` and `co fetch`; Chinese
typed into an empty Feishu editor; every commit through CI on Python 3.10–3.13,
Windows and macOS.

New and stable: chat and unattended turns fail closed, `allowed: false`
denies and a skill's frontmatter is a permission file (#1881, #1873);
`co auth microsoft` asks once for everything a user can grant, with a core
fallback, and `co onenote` / `OneNote()` with numbered navigation; `co search`
/ `co fetch`; session watches in `co ai`; `co outlook reply --all`; WhatsApp pictures and files; `co
audit` for any CLI's help; Gemini 3.8 as the default model with free
`co/gemma` / `co/llama`; the paid browser on Chromium 154. Shipped and
labelled Experimental: the Personal Wiki (long-term supported in 1.9.0),
`co discord`, `co slack`, the Telegram inbox verbs,
`co claude` and `co tiktok`. WhatsApp through the Cloud API waits until after
2.0. See [1.8.9 notes](docs/releases/1.8.9.md).

### Superseded: 1.8.8 (stable, published)

Tested by strangers. Twelve previews (1.8.8b1–b12) fed it, and the stable
claim rests on how they were checked: five testers installed each candidate
from PyPI into an empty profile and used it as a new user — first run, the
browser, every inbox, hosting one agent on two devices, and the experimental
commands — three times (1.8.8b7, b9, b11), each round's findings fixed from a
failing test before the next. The last walk found nothing in hosting and one
thing in benchmarks, fixed in b12.

New and stable: one conversation on two devices, with every approval answer
naming its request; skill benchmarks (`co benchmark`, `co eval run`) whose
agent cannot read the answers; `co browser network`/`cookies` with deadlines
on every command; `co schedule`; a Python `connect()` whose timeout is a
deadline. Shipped and labelled Experimental in every help surface: the
Personal Wiki (long-term supported in 1.9.0), `co claude`, `co discord`, the
Telegram inbox verbs and `co tiktok`. Fixed since 1.8.7 and reproduced on it: a
visitor's Home page showed the owner's prompts; `co deploy` deleted a symlinked
server `.venv`; `co auth status` signed you in; the project `.env` was never
read; Outlook calendar reads failed on Python 3.10; httpx and pydantic had no
upper bound. See [1.8.8 notes](docs/releases/1.8.8.md).

### Superseded: 1.8.6 (stable, published)

WhatsApp as an inbox, on a number a person already uses. `co whatsapp` links a
device, sees the groups that number is in, and answers only where it was
addressed — a plain `@` in a group, or a reply quoting something the bot said.
Nine verbs became twelve: `edit` replaces what the bot already put in a room and
`delete` takes it back for everyone, which is what turns a wrong answer in front
of a customer from permanent into a mistake. Text is read as Markdown and
translated into WhatsApp's own marks, because the thing writing it is a model
and `**ready**` was arriving with the asterisks still attached.

Local models are a first-class target: `ollama/…` does text, structured output
and tool calling, and points at nothing else when the local server is down.
Mail listings take `--since` and `--until` and compose with `--json` rather than
dropping one of the two. Calendar invitations actually notify their attendees.

**The gate was #1555's requirement that WhatsApp be accepted against a real
account** — not a mock, not a fixture. It closed on 19 September: a linked
number, real group traffic with mention gating checked case by case, two
unattended reconnects, and the new verbs used to delete messages the bot had
already sent into a customer's group. The record is
[docs/acceptance/1.8.6/release-candidate-2026-09-19.md](docs/acceptance/1.8.6/release-candidate-2026-09-19.md),
written against the package installed from PyPI rather than this checkout.

Nine previews (1.8.6a1 through a9) fed this release, and the shape of the cycle
is the thing worth recording: the offline suite grew to 10,431 tests and
reported **none** of the twelve defects that were fixed. Eleven were found by
somebody using the software — `mentioned: false` on a real mention, `✓ reachable`
from four facts that are not the network, a `cancel` that deleted a different
message, a listener that printed nothing after being unlinked, a log that showed
a message nobody had seen, and a `send` with no text that delivered an empty
bubble and exited 0. Two of those were found in a build published an hour
earlier.

See [1.8.6 notes](docs/releases/1.8.6.md) for the known limits: `edit` and
`delete` are WhatsApp-only — Feishu and Lark name the endpoints and say nobody
has wired them up — and there is still no sender allowlist until 1.9.

### Superseded: 1.8.5 (stable, published)

A Feishu or Lark bot as a directory of files — nine verbs, an atomic take, and a
message sent while the listener was down read back on reconnect and queued
exactly once. That last property was the release gate, open since 8 September,
and it closed on a live tenant on the 15th: history recovery delivered the
during-gap message with no WebSocket line for it. What had blocked it was not a
defect in the recovery code but a bot permission that neither setup route
granted, so the path had never once been allowed to run.

The command line's own contract is audited rather than asserted now: a refusal
names one next step instead of two, a typo ends at a runnable command rather than
`--help`, and `co commands` lists all 199. `co gcalendar` invitations reach their
attendees — `sendUpdates` was never passed, so an event with `--attendees`
notified nobody, and the confirmation read the same whether three people were
invited or none.

Eleven previews (1.8.5a1 through b11) fed this release. The offline suite passes
9,491 tests; the live acceptance record is
[docs/acceptance/1.8.5/lark-live-2026-09-15.md](docs/acceptance/1.8.5/lark-live-2026-09-15.md).
See [1.8.5 notes](docs/releases/1.8.5.md) for the known limits — no sender
allowlist until 1.9, and the reconnect run reproduced a killed and a frozen
listener rather than an aborted transport.

`co env pull` (#1476) and `co browser import` (#1477) were planned for this line
and are not in it; both moved to 1.8.6 rather than being left as labels that
disagree with the release.

### Superseded: 1.8.4 (stable, published)

This release promotes the reviewed global configuration, Gmail and Synology work,
and includes `co env`, Outlook credential diagnostics and calendar commands.
The four final fix PRs (#1467–#1470) passed their checks before merging.
The combined suite passed 8,666 tests with 21 skipped and 79.79% coverage;
11 installed-wheel tests passed. Real Gmail/Drive and one physical NAS were
exercised, including browser password, expiry and revocation checks.
Microsoft request contracts have mocked coverage; no live Microsoft tenant was
used. Control Center hosting remains a separately deployed companion service.
See [1.8.4 notes](docs/releases/1.8.4.md) for migration and acceptance limits.

The planned 1.8.4b1 was not published separately; its reviewed changes are included
in 1.8.4. Publication is performed and verified by the immutable-tag workflow.

## Release candidate: 1.8.6a1 (alpha)

A model that runs on your own machine: `model="ollama/…"` needs no key and no
credits, and any other local runtime is reached with an explicit `base_url`. That
address is checked before any name inference, which is a safety rule rather than
a preference — a model called `gpt-4` in LM Studio would otherwise route on its
name and hand `OPENAI_API_KEY` to whatever is listening on that port. Existing
routing is unchanged, including an unknown name still being an error.

WhatsApp joins Feishu and Lark as an inbox provider behind an optional extra,
connecting as a linked companion device because the Cloud API has no way to join
a group a human created. Mail listings take `--since` / `--until`, Outlook gains
`--json`, and `co gmail inbox --since --json` refuses rather than silently
dropping the window. `done.jsonl` and `sent.jsonl` now name the consumer that
handled each message, closing a 1.8.5 known limit.

Stable remains 1.8.5. **WhatsApp has not been accepted against a real account** —
no device linked, no message sent or received — and #1555 requires that before
1.8.6 is stable.
See [1.8.6a1 notes](docs/releases/1.8.6a1.md).

### Superseded: 1.8.5b11 (beta, published)

The command line says what to run next, and calendar invitations reach people.
`co gcalendar` never passed Google's `sendUpdates`, so an event with attendees
invited nobody — and `Event created` read the same whether three people were
invited or none, which is why it survived until a client's guest said they got
nothing; update and delete were worse, never telling anyone a meeting had moved.
Audited against `useful_skills/cli-skill-design`: every deliberate refusal
printed two next steps, a typo ended at `--help` even when Click had worked out
the answer, two failures named no command at all, and the `co env` skill had
never learned about b9. A missing bot permission is now a link away rather than
a Developer Console visit. #1462's reconnect gate passed — history recovery had
never been allowed to run, and once it was, a message posted during a 90-second
gap came back exactly once. Stable remains 1.8.4: cutting `X.Y.0` is a
deliberate decision, not a consequence of a green checklist.
See [1.8.5b11 notes](docs/releases/1.8.5b11.md).

### Superseded: 1.8.5b10 (beta, published)

`co auth lark` creates an application and returns its secret, which b9 said it
could not. The failure was never the tenant or the region: we printed the URL the
SDK hands over, `<open-host>/page/launcher?user_code=…`, and that page renders
"Link expired" whenever its own ack call fails — for a code the server reports as
pending in the same second. `lark-cli` discards that URL and builds
`<open-host>/page/cli?user_code=…`; pointed there, the same tenant produced the
creation form, an application and a 32-character secret. b9's warning, which sent
people to the Developer Console, is deleted, and b8's accounts-domain override is
removed because brand selects the verification host rather than where the
protocol begins. `--app-id` reuse works too — b9 said otherwise, having only
tested it against the launcher. Stable remains 1.8.4: the reconnect-gap gate in
#1462 has not passed.
See [1.8.5b10 notes](docs/releases/1.8.5b10.md).

### Superseded: 1.8.5b9 (beta, published)

An app secret can be stored encrypted. `co env set --secret` writes ciphertext
under a key derived at a SLIP-0013 path and kept nowhere, and `co env rotate`
moves it to the next index; the root is `.co/keys/agent.key`, not the optional
`recovery.txt`, so deleting a written-down recovery phrase cannot orphan a
secret — and the twelve words still reach it, because the agent key is itself
derived from them. Alongside it, `co env set --from-console` accepts the one app
credential a person can legitimately type, and `co auth lark` reports the
server's real link lifetime and explains the "Link expired" page that some
data-residency tenants render over a live code (#1537 — WRONG CAUSE, corrected in b10). Stable
remains 1.8.4: the reconnect-gap gate in #1462 has not passed.
See [1.8.5b9 notes](docs/releases/1.8.5b9.md).

### Superseded: 1.8.5b8 (beta, published)

`co auth lark` begins on the Lark accounts domain and says Lark throughout.
It used to print an open.feishu.cn link — the SDK starts on Feishu whichever
brand you ask for and only switches after the scan — and its remedies told a
Lark user to run `co auth feishu`. `brand` decided the env prefix and nothing
else; now it decides everything beside it, and the reuse command offered from
lark-cli's config takes its verb from the application's recorded brand. Stable
remains 1.8.4: the reconnect-gap gate in #1462 has not passed.
See [1.8.5b8 notes](docs/releases/1.8.5b8.md).

### Superseded: 1.8.5b7 (beta, published)

A page the site opens for itself — a payment popup, a `target="_blank"` link —
can be reached now. `list_pages` shows the browser's real pages with the session
driving each, `switch_page <index>` points a session at one, and `tab ls` counts
what it cannot show and names the verb. Not the `use`/`switch` removed in 1.8:
that chose which *session* a bare command meant; this chooses which *page* a
session drives. Stable remains 1.8.4: the reconnect-gap gate in #1462 is the
Feishu inbox and has not passed.
See [1.8.5b7 notes](docs/releases/1.8.5b7.md).

### Superseded: 1.8.5b6 (beta, published)

`onionwright` is published to PyPI now, so ConnectOnion installs the paid
browser's driver from there instead of through a signed-manifest download —
289 lines of authenticate/verify/fetch/hash replaced by one requirement string,
and `pip install 'connectonion[wtf]'` works. The browser binary stays
licence-gated and the runtime licence is still checked at launch; a test asserts
it. Stable remains 1.8.4: the reconnect-gap gate in #1462 is the Feishu inbox
and has not passed.
See [1.8.5b6 notes](docs/releases/1.8.5b6.md).

### Superseded: 1.8.5b5 (beta, published)

Asking for the paid engine now fetches the private client it runs on, instead of
returning an instruction to run a second command that, on an externally-managed
interpreter, failed too. Importing ConnectOnion and taking the free engine still
never mutate a Python environment: only a typed `--engine wtf` fetches anything.
Separately, the paid browser now runs on Intel Macs — its object had been staged
since 2026-09-04 and unpromoted because that day's native gate failed; the re-run
passed on real Intel hardware on 2026-09-13 and the catalogue entry shipped in
oo-api v0.1.17. Stable remains 1.8.4: the reconnect-gap gate in #1462 is the
Feishu inbox and has not passed.
See [1.8.5b5 notes](docs/releases/1.8.5b5.md).

### Superseded: 1.8.5b4 (beta, published)

`co browser install-onion` reported `pip could not install Onionwright (exit 1)`
when pip had in fact declined by policy — PEP 668's externally-managed marker,
the default on Homebrew and most distro Pythons — and had named the override
itself. pip's output is now captured so a refusal can be told from a failure,
printed back either way, and a policy refusal names the interpreter and both
routes out. `--break-system-packages` is new and opt-in. Stable remains 1.8.4:
the reconnect-gap gate in #1462 has not passed.
See [1.8.5b4 notes](docs/releases/1.8.5b4.md).

### Superseded: 1.8.5b3 (beta, published)

Two fixes an unattended agent paid for before we found them. `co browser wait`
takes seconds while every neighbouring knob is named in milliseconds, so
`wait 2500` meant forty-one minutes holding a tab's lock — capped at 60s and
refused before the lock. And a daemon pinned to an engine refused every bare
command, `close` included, while telling you to run `close`: `auto` is no
preference now, page-less verbs are never gated, and a refusal names only
commands that daemon would accept. Stable remains 1.8.4: the reconnect-gap gate
in #1462 has not passed.
See [1.8.5b3 notes](docs/releases/1.8.5b3.md).

### Superseded: 1.8.5b2 (beta, published)

Four things `b1` made you type or guess: `co browser config` sets a default
engine so `--engine` is an override rather than the only way in; the paid
engine is called `wtf`, its product name; `serve` is `consume`; and
`co auth feishu --app-id` authorizes a bot you already have. Every exit on
the inbox surface now names a command to run next, and a `co-inbox` skill
ships with a test that diffs it against `--help`. Stable remains 1.8.4: the
reconnect-gap gate in #1462 has not passed.
See [1.8.5b2 notes](docs/releases/1.8.5b2.md).

### Superseded: 1.8.5b1 (beta, published)

Everything 1.8.5 is meant to contain is in one package: the Feishu and Lark
inbox (`co feishu listen | receive | send | reply`, `co auth feishu`, the
Host consumer lifespan and `co ai --listen`), and the permission work from
the two previews. The surface is complete and frozen; what is missing is
evidence, not code. The no-loss-across-a-reconnect gate in #1462 has not
passed — the repair in `inbox/recovery.py` is offline-tested and has not
been run against a real group — so 1.8.5 stable waits for it.
See [1.8.5b1 notes](docs/releases/1.8.5b1.md).

### Superseded: 1.8.5a2 (preview, published)

`1.8.5a1` let an unattended agent read its own output by adding thirty
command names to a list. This preview stops keeping the list: an ordinary
command runs, and what holds one back is a category of consequence —
destroys files, reaches credentials, writes outside the workspace, leaves
the machine, runs a program the policy cannot read. A filter no longer
needs a grant of its own, so `Bash(co browser *)` is not defeated by
`| head -40` (#1488), and a planning tool is recognised by what owns it
rather than by method names that collide with delete and read tools
(#1447). See [1.8.5a2 notes](docs/releases/1.8.5a2.md).

### Superseded: 1.8.5a1 (preview, published)

An unattended agent could not run `head`. In Auto only eleven test/build
commands auto-approved, so a scheduled run died on
`co browser … get_text | head -40` — the granted browser command, refused
because of the filter on its output (#1481). Read-only commands now run;
`sed` and `awk` deliberately do not, because they take a program and a
program is code. A shell redirect is held to the write tool's rule, and key
material is refused by path, name and suffix wherever it sits, by shell
command and by tool alike.

The other half of the same complaint is fixed here too: a grant somebody wrote
down was being ignored. `Bash(curl *)` in an operator's own `host.yaml` was
refused unattended and asked every time with a person present, and a skill's
declared `tools:` bought nothing at all — eight of nine hand-written grants
were ignored on 1.8.4. An explicit grant now runs the call for any effect
class, while a wildcard is honoured only for the effect its own text names,
and the 78 grants that ship in the template are marked as such so they keep
their old narrow reading. A refusal also names the line to write now, in both
places that work, because a refusal nobody can act on gets worked around
rather than fixed.

This is a preview because it widens a security default, and a widened default
earns a round of real use before everyone gets it on upgrade. Exercising it
found seven further defects, six of them by running the thing rather than
reading it: a `quiet=True` agent — every unattended run — crashed on every
auto-approved call; the policy decision never reached the run trace;
`read_file` allowed what `cat` refused; `cat << EOF > file` was unparseable
and therefore refused; `awk 'BEGIN{system(...)}'` was allowed, which the pull
request had itself named as its least-confident point; `cat $(cat which_file.txt)` was
an unchecked read; and an adversarial sweep refused twenty-five of
twenty-six bypasses, the twenty-sixth being `make install`, which 1.8.4 had
allowed as focused verification and which is now narrowed.

Offline suite: 8,805 passed, 21 skipped, on Python 3.10–3.13. Verified through
the real `co ai` unattended, not only the harness: the failing production
command works, a `.pem` read is refused by policy, and `awk` with `system()`
is refused. The Feishu/Lark mailbox planned for this line is not in this
preview; its no-loss reconnect gate is open (#1462).

Stable remains 1.8.4. This is not Latest and needs `--pre` or an exact pin.
See [1.8.5a1 notes](docs/releases/1.8.5a1.md).

## Superseded candidate: 1.8.4a2 (preview, published)

This preview fixes Gmail send-receipt recovery when Google rewrites Message-ID.
Reviewed MIME carries a provider-preserved attempt marker; recovery requires a
unique match within one bounded, complete metadata page and never blindly resends.
The real installed-wheel Gmail/Drive journey passed, including simulated lost
receipt recovery, mailbox operations and private collision-safe downloads.

Core regression: 8,568 passed, 21 skipped and 184 live tests excluded. Local
browser flows, loopback storage and six configured provider reads passed.
Physical NAS acceptance still needs a reachable profile and disposable directory.
Stable remains 1.8.3; this does not authorize final 1.8.4 or cloud provisioning.
See [1.8.4a2 notes](docs/releases/1.8.4a2.md) and the
[local acceptance record](docs/acceptance/1.8.4-live-followup/README.md).

## Current Version: 1.9.9a16

Preview 1.9.9a16 checks possible handoffs on the same mail page and handles missing subjects. Stable stays on 1.9.8. See the [preview notes](docs/releases/1.9.9a16.md).

- 1.9.9a16 (handoff inbox transfers and missing subjects #4844).
- 1.9.9a15 (full agent addresses, draft edits and status reply queries #4841).
- 1.9.9a14 (account reads #4837, remote command deadlines #4838 and direct handoff messages #4839).
- 1.9.9a13 (REM #4788, #4789 and #4821, subscription refresh #4768, handoff #4771 and Gmail #4761).

---

## Previous preview: 1.9.9a12

Preview 1.9.9a12 is 1.9.9a11 with four fixes that missed it: `co handoff open` #4729, Outlook attachments up to 25 MB #4733, the reason for a refused Drive share #4725 and the paused night in REM's Today #4754. Stable stays 1.9.8 (1.9.8.post1 on PyPI). See the [preview notes](docs/releases/1.9.9a12.md).

- 1.9.9a12 (handoff #4729; Outlook attachments #4733; Drive errors #4725; REM #4754).

---

## Previous preview: 1.9.9a11

Preview 1.9.9a11 holds the finished work and fixes for 1.9.9, picked onto `release/1.9.9` from 1.9.9a10, with the paid WTF Browser as the default for `co browser`. This preview includes experimental `co sandbox` (#4730). Other new connections wait for 1.9.10. Stable stays 1.9.8 (1.9.8.post1 on PyPI). See the [preview notes](docs/releases/1.9.9a11.md).

- 1.9.9a11 (WTF Browser default #4044; default model #4336, #4432; password fields #4523; handoff #4418, #4421, #4520; Trust Agent opt-in #4517; `co schedule` #4441; REM #4338, #4420, #4424, #4437, #4521; LinkedIn #4226; mail and calendar #4563, #4564, #4565, #4569, #4571; REM #4535, #4537; `co transfer`, `co reset`, `co eval` #4581, #4577, #4578).
- Bug fixes from December 27: REM #4536, #4538, #4539; browser #4541, #4542, #4546; mail and calendar #4566, #4567, #4568, #4570, #4572, #4574; Google #4108, #4529, #4573, #4576, #4590, #4702; settings and chat #4579, #4580, #4583, #4587, #4634, #4700; other commands #4533, #4556, #4575, #4582, #4584, #4585, #4586, #4589, #4681, #4682.

## Previous preview: 1.9.9a10

Preview 1.9.9a10 retries a refused WeChat update once with a narrower request and counts pages with new citations separately from messages collected. Stable stays 1.9.8. See the [preview notes](docs/releases/1.9.9a10.md).

- 1.9.9a10 (REM automatic WeChat history recovery and citation numbering #4138).

## Previous preview: 1.9.9a9

Preview 1.9.9a9 uses one verified WTF Browser app on macOS. Stable stays 1.9.8.
See the [preview notes](docs/releases/1.9.9a9.md).

- 1.9.9a9 (Shared macOS WTF Browser installation and launch path in status).

## Previous preview: 1.9.9a8

Preview 1.9.9a8 selects the newest compatible WTF Browser from the signed catalogue. A fresh download gets its own time and macOS updates both installed copies. Stable stays 1.9.8. See the [preview notes](docs/releases/1.9.9a8.md).

- 1.9.9a8 (WTF Browser catalogue selection, interrupted downloads and macOS app updates #4124).

## Previous preview: 1.9.9a7

Preview 1.9.9a7 extends WeChat search across local history and reports unfinished REM work. Stable stays 1.9.8. See the [preview notes](docs/releases/1.9.9a7.md).

- 1.9.9a7 (WeChat local history #4059, REM catchup recovery and per-contact progress #3981, skills discovery #4121 and #4122).

## Previous preview: 1.9.9a6

Preview 1.9.9a6 ships what landed on main after 1.9.9a5, including the handoff send that no longer waits on a managed model (#4117). The calling agent writes the report and passes `--report`. From a plain terminal, `send` fills a short report from the conversation.

It also carries experimental connectors, `co gsc`, `co gmail send --at`, Gmail and Outlook `--since` listing the whole window, `co browser` tab and typing fixes, and REM notebook, catchup, citation and Bot recovery work. Stable stays 1.9.8. See the [preview notes](docs/releases/1.9.9a6.md).

- 1.9.9a6 (handoff report #4117, #4019; connectors #3932, #3933, #3934, #3926; `co gsc` #3972; mail #3996, #4062; browser #4034, #4040, #4050, #4063, #4064; REM and Host work merged since 1.9.9a5).

## Previous preview: 1.9.9a5

Preview 1.9.9a5 fixes what a real-account smoke test of 1.9.9a4 found (#3786):
- A WhatsApp send with no text now says so instead of failing as `'text'`.
- Outlook previews drop invisible padding, and `--mailbox` keeps the current sign-in.
- `co rem doctor`, `status`, `sync --dry-run` and `sources` now say what is true for the reader.

It also carries REM To Do completion and swipe, read-only task Markdown, and offline speech providers for `co asr`. Stable stays 1.9.8. See the [preview notes](docs/releases/1.9.9a5.md).

- 1.9.9a5 (smoke-test fixes #3863, #3865, #3866, #3867; #3820, #3821, #3827).

## Previous preview: 1.9.9a4

Preview 1.9.9a4 lets an explicit effort win over the effort in an Antigravity model's name: agy's names such as
`gemini-4-hydrogen-high` are one model at one effort, and agy refuses the name with a different `--effort`, which REM
sent whenever a level's model and effort disagreed. REM's model picker now lists `gemini-4-hydrogen` once and the effort
is chosen on its own. Stable stays 1.9.8. See the [preview notes](docs/releases/1.9.9a4.md).

- 1.9.9a4 (Antigravity model names and effort, #3809).

## Previous preview: 1.9.9a3

Preview 1.9.9a3 makes `co auth microsoft --read-only` work through OpenOnion's own Microsoft app, with no app of your
own: the sign-in and every refresh ask for exactly the read-only mail scopes and refuse a wider token, a refused sign-in
prints an admin link that approves reading mail only, and the sign-in can be finished from a server reached over SSH by
pasting back the address the browser stopped on. Stable stays 1.9.8. See the [preview notes](docs/releases/1.9.9a3.md).

- 1.9.9a3 (Microsoft read-only sign-in through the broker, #3815, #3817; oo-api#313).

## Previous preview: 1.9.9a2

Preview 1.9.9a2 fixes `co browser` where it stalled or failed without saying why: a sandboxed process that may not
reach the running browser now says so instead of starting a second one, a named tab no longer takes over the WTF Browser
window you are using, a macOS Keychain prompt and the first-run engine download are named when a command times out,
and `co browser status` shows which co version the running browser came from. Stable stays 1.9.8. See the [preview notes](docs/releases/1.9.9a2.md).

- 1.9.9a2 (co browser fixes, #3812).

## Previous preview: 1.9.9a1

Preview 1.9.9a1 adds the connector features planned for 1.9.9 in one build (#3786, #3787): Outlook shared mailboxes
with a read-only sign-in, several Microsoft accounts, OneDrive and SharePoint folders shared by link, WhatsApp groups by
name, mentions, voice-note text and large downloads, Google Drive filters, checks and sharing, Google Sheets rows,
Notion writes, live Notion, Jira and OneNote reads for REM, and Antigravity as a harness and token provider. Stable stays 1.9.8. See the [preview notes](docs/releases/1.9.9a1.md).

- 1.9.9a1 (connector features for 1.9.9, #3786).

## Previous stable: 1.9.8

Stable 1.9.8 is 1.9.8a26's code plus the fixes merged for it on 2026-12-17, released by the owner's decision
("你帮我发布吧", "继续，直到发布"). Twenty-six previews (1.9.8a1–a26) fed it. Previews were labelled Alpha; this release
moves the PyPI classifier to Production/Stable. The REM browser tests that #3743 names are stale and skip in CI, which
installs no browser; the notes say what else is known. See the [1.9.8 notes](docs/releases/1.9.8.md).

- 1.9.8 (stable; REM Bots, To-do and Memory, Tasks with answers, remote co rem, WeChat and device checks overnight, Discord DMs, and fixes to tools, trust and upgrades).

### Previous candidate: 1.9.8a26
REM distinguishes reused WeChat message numbers and reports collection progress.
See the [preview notes](docs/releases/1.9.8a26.md).

- 1.9.8a26 (WeChat collection and citation checks, #3752).
- 1.9.8a25 (REM reviews of short messages containing line breaks, #3750).
- 1.9.8a24 (REM review timeout reporting and WeChat retry evidence, #3748).
- 1.9.8a23 (searchable REM Bot list, role portraits and per-conversation drafts).
- 1.9.8a22 (REM WeChat routing, notebook write contention and compressed sessions, #3745).
- 1.9.8a21 (Discord DM history, local search, server administration and the co-discord skill).
- 1.9.8a20 (REM resumes citation checks for messages containing double quotes, #3740).
- 1.9.8a19 (Task answers, shared draft review, local Bot settings and connections, #3731).
- 1.9.8a18 (nightly device checks, Bot sessions, privacy tags and supplements, #3727, #3730).
- 1.9.8a12 (the rail is three places: Home, Bots and Memory, #3669).
- 1.9.8a13 (the live Home shows Bots before the full notebook loads, #3698).
- 1.9.8a14 (remote co rem: pairing, named refusals, pages by query, #3699).
- 1.9.8a15 (Bots are our Bots: role packs, five defaults, sessions in Memory, #3707).
- 1.9.8a16 (the logo is Home; the rail is To-do, Bots and Memory, #3712).
- 1.9.8a17 (truthful reader, scrolling Home, one-line rows, hand work to Bots, Bot conversations, Connections, #3718).
- 1.9.8a11 (investigations read the collect's header ledger, not the mailbox, #3693).
- 1.9.8a10 (WeChat and Mail are tags, not a separate Source row, #3687).
- 1.9.8a9 (WeChat-only people no longer scan the whole mailbox, #3682).
- 1.9.8a8 (the owner's remote page built at Host start, #3573; policy migration dry run, #3662; discovery question budget, #3659).
- 1.9.8a7 (Task migration into notebook.db, replay verification, and Markdown export, #3662).
- 1.9.8a6 (Gmail draft discovery and pending device Tasks, #3659).
- 1.9.8a5 (Settings ▸ Models, provider discovery, funding and the runner hint, #3496, #3500, #3502, #3541 and #3658).
- 1.9.8a4 (Porcelain principle rows, consistent decision evidence and compact expanded decisions, #3652).
- 1.9.8a3 (co browser after co rem upgrade, #3654 and #3655).
- 1.9.8a2 (REM task records and migration, #3636 and #3651).
- 1.9.8a1 (REM skin settings and reader audit fixes, #3643 and #3646).

### Stable release: 1.9.7

Stable 1.9.7 is 1.9.7rc44's code, released by the owner's decision on 2026-12-07 after forty-four
release candidates. Published candidates are labelled Beta; this release moves the PyPI classifier to
Production/Stable. The opt-in browser suites (`CO_REM_BROWSER_TEST=1`) were red on main at release (#2868, #3521,
#2320; not a CI gate), and the notes say what else is known. See the [1.9.7 notes](docs/releases/1.9.7.md).

- 1.9.7 (stable; the REM reader redesign, context-flow policy, SQLite store, WeChat and Discord sources, Hosts on Claude Code).

### Previous candidate: 1.9.7rc44
Release candidate 1.9.7rc44 defers a timed-out WeChat onboarding step while other REM work continues.
Stable remains 1.9.6. See the [candidate notes](docs/releases/1.9.7rc44.md).

- 1.9.7rc44 (REM onboarding timeout recovery and held/partial receipts, #3641).

### Previous candidate: 1.9.7rc43
Release candidate 1.9.7rc43 for 1.9.7 targets REM queue recovery, mail index consistency,
Host relay reconnects, and session persistence. Stable remains 1.9.6.
See the [candidate notes](docs/releases/1.9.7rc43.md).

- 1.9.7rc43 (REM queue recovery and mail index, Host reconnect and session storage, reader focus).

### Previous candidate: 1.9.7rc42
Release candidate 1.9.7rc42 for 1.9.7 previews moving published REM Markdown
between devices. Stable remains 1.9.6. See the [candidate notes](docs/releases/1.9.7rc42.md).

- 1.9.7rc42 (REM Markdown revision sync, #3628).

### Previous candidate: 1.9.7rc41
Release candidate 1.9.7rc41 for 1.9.7 adds support for authorized ordinary SSH devices and device-level context-flow policy. Stable remains 1.9.6. See the [candidate notes](docs/releases/1.9.7rc41.md).

- 1.9.7rc41 (authorized ordinary SSH devices and device context-flow policy).

### Previous candidate: 1.9.7rc40
Release candidate 1.9.7rc40 for 1.9.7 fixes `co rem open` after snapshot cache cleanup and restores readable Today rows and Waiting on others navigation (#3624). Stable remains 1.9.6. See the [candidate notes](docs/releases/1.9.7rc40.md).

- 1.9.7rc40 (REM snapshot recovery, Today task row width, and Waiting on others navigation #3624).

### Previous candidate: 1.9.7rc39
Release candidate 1.9.7rc39 for 1.9.7: Today uses the Waiting-for-you row, the calendar and the week's weather are on Today again and the night's curve sleeps only where work ran (#3603); one chosen state and lifted tables in every place (#3608); a sensitive passage is frosted glass over a stand-in and its words leave the page until cleared (#3604); every place is in the rail on a computer, with pages for Principles, Decisions, Opportunities and Works (#3091, #3095); the knowledge graph is 3D wherever 3D can run (#3603); session pages keep the agent's replies, count desktop and phone turns, and fold one program's job into one page (#3604); replies that need a yes/no or a time offer buttons (#3301). Known gaps and the unchanged night schedule are in the [candidate notes](docs/releases/1.9.7rc39.md).

- 1.9.7rc39 (Today row, calendar and weather, curve #3603; one look #3608; frosted cover #3604; rail and places #3091 #3095 #3096 #3097 #3506; 3D graph; sessions import; reply choices #3301; Keys #3451).

### Previous candidate: 1.9.7rc38
Release candidate 1.9.7rc38 for 1.9.7: the reader's page is near pure white with soft depth, a waiting row keeps its controls and its height under the pointer, and each page decides what its right half is for (#3589); Principles says its caveat once on the place and dates each principle by the decisions it rests on (#3588); the Sessions list folds a job that ran many times into one row, gives an unsummarised session an honest title and pages evenly (#3587); at 只看公开 the places about the owner's own people, items, keys, machines and sessions are closed, one hidden item is one curtain, and the badge, the tab and the hidden line agree (#3586); `co auth notion` signs in through Notion or takes a pasted token (#3455). See the [candidate notes](docs/releases/1.9.7rc38.md).

- 1.9.7rc38 (white page with depth, steady waiting rows, planned right half #3589; Principles caveat and dates #3588; Sessions list #3587; 只看公开 per place #3586; co auth notion #3455).

### Previous candidate: 1.9.7rc37
Release candidate 1.9.7rc37 for 1.9.7: every person, organisation, agent and device has a policy file beside its page, and what REM sends is decided from it: the owner chooses per topic whether it goes by itself, asks first or is never mentioned; what must wait becomes an approve item in Today with a 24-hour expiry; a project is suggested as public only when its repository was checked, and once the owner confirms, replies about its published content go by themselves (#3542). The bright green is #00ff85 in the reader's skins, the Control Center, the starter page and the API docs (#3582). The policy stage and the reply writer's topic choice have not been run with a real model. Stable remains 1.9.6. See [candidate notes](docs/releases/1.9.7rc37.md).

- 1.9.7rc37 (a policy per person, organisation, agent and device, held flows in Today, public projects #3542; the bright green is #00ff85 #3582).

### Previous candidate: 1.9.7rc36
Release candidate 1.9.7rc36 for 1.9.7: co rem status reads each whole-notebook scan once and says it is counting, about twice as fast, and prints only its card (#3516, #3514); Today's sleep curve reads like a real hypnogram: idle is awake at the top, each run sinks to the depth of its work, every run is marked, and a run's stage reads in the owner's words (#3520, #3504); a round start that passes the deadline resumes after the steps it finished, and when Gmail or WeChat has brought nothing for days, the night card's first line says so in amber, grouped by day, with its cause and the owner's fix (#3525, #3524); a person page says what they know from the owner (#3547); one person on two pages is found again (#3537); People, the graph and Organisations give one number (#3538); rows keep two lines and Done means finished (#3540, #3539); Today's hand-off count and clock (#3518, #3517); the calendar, WeChat and look-rule fixes (#3503, #3523, #3558); trust-list removal (#3563). Stable is 1.9.6. See [candidate notes](docs/releases/1.9.7rc36.md).

- 1.9.7rc36 (status reads once #3516/#3514; hypnogram stage depth #3520/#3504; collection-stall resume and quiet-source line #3525/#3524; Today summary rows #3513; flow record #3547; one person #3537; one count #3538; rows and Done #3540/#3539; hand-off count #3518; notebook clock #3517; calendar #3503; WeChat wedge #3523; look rule #3558; trust removal #3563).

### Previous candidate: 1.9.7rc35
Release candidate 1.9.7rc35 shows overnight model tokens and attributable Codex quota estimates in REM Today (#3488). Remote REM reads a cached compressed snapshot. Stable remains 1.9.6. See [candidate notes](docs/releases/1.9.7rc35.md).

- 1.9.7rc35 (REM Today shows overnight model usage and Codex quota estimates where available, #3488. O Chat reads a cached compressed REM snapshot.)

### Previous candidate: 1.9.7rc34
Release candidate 1.9.7rc34 fixes the unattended REM upgrade and reader handoff on macOS (#3483), and labels the full-screen writer in Today's task draft drawer (#3484). Stable remains 1.9.6. See [candidate notes](docs/releases/1.9.7rc34.md).

- 1.9.7rc34 (Nightly REM upgrades rebuild an incompatible reader index, preserve the usable page if preparation fails, and switch the reader on its existing URL once idle, #3483. Today's task draft drawer shows Write full screen, #3484).

### Previous candidate: 1.9.7rc33
Release candidate 1.9.7rc33 closes server-side shared-snapshot privacy leaks (#3435 P0, #3436, #3417, #3387) and isolates non-default notebooks from HOME's WeChat keys (#3375), adds visible localized `Write full screen` / `全屏写` actions on Today reply cards (#3479), fixes phone knowledge graph priority node labels, middle-truncation, tap-to-inspect, and accessible mini-graph links (#3390 / #3466), fixes data truthfulness across elapsed appointments (#3439), Memory changes (#3438), organisation member counts (#3437), and unified translation counts + Keys loading state (#3364), upgrades the opt-in `overnight` schedule to the 10-wave `22:00`–`02:30` cadence with `03:00` cutoff and late-wave task gating (#3480), keeps macOS REM live Hosts inside the owner's `Aqua` GUI session via `gui/$UID` LaunchAgent across upgrades (#3317), and ships Notion markdown/list improvements (#3452). Stable remains 1.9.6. See [candidate notes](docs/releases/1.9.7rc33.md).

- 1.9.7rc33 (Server-side shared-snapshot privacy redaction #3435/#3436/#3417/#3387/#3375; visible Today `Write full screen` #3479; phone KG labels #3390/#3466; data truthfulness #3439/#3438/#3437/#3364; 10-wave 03:00 overnight profile #3480; macOS Aqua LaunchAgent Host #3317; Notion `page --md` #3452).

### Previous candidate: 1.9.7rc32
Release candidate 1.9.7rc32 splits the 22k-line `reader.html` monolith into modular `connectonion/rem/reader_ui/` source files with zero-build Python memory assembly (#3478), introduces an opt-in five-start `overnight` REM schedule profile (`00:00`–`03:00` with a hard `03:30` continuation cutoff to protect daytime five-hour rolling quotas, #3480), adds atomic staged `co rem upgrade` automation with post-upgrade HTML cache prewarming and resilient scheduled wrappers (#3363, #3474), pins REM's local live Host to dedicated preferred port `18765`, adds macOS tab reuse and daily-deduped `co rem open --morning`, and extends browser post-upgrade build polling to 180 seconds with a persistent reload fallback. Stable remains 1.9.6. See [candidate notes](docs/releases/1.9.7rc32.md).

- 1.9.7rc32 (Modular `reader_ui/` split #3478; five-start `overnight` schedule profile #3480; atomic overnight `co rem upgrade` with HTML prewarm #3363/#3474; stable local REM port `18765` and tab deduplication).

### Previous candidate: 1.9.7rc31
Release candidate 1.9.7rc31 introduces REM's Cold Porcelain visual grounding, four pluggable skins (`Porcelain`, `Klein`, `Onion`, `Classic`) across light and dark modes, a three-column entity/entry reading layout, and 56 real-notebook fixes across `#view=open` batch triage, `cover`/`public` quote redaction, Evidence Drawer stacking, 1,300+ contact table pagination, sub-120ms live search, 2D/3D graph theme sync, and cross-platform Keychain import error handling (#3470). Stable remains 1.9.6. See [candidate notes](docs/releases/1.9.7rc31.md).

- 1.9.7rc31 (REM Porcelain-Viridian 4 skins, 3-column reading layout, and 56 real-notebook UI/privacy/performance/vault fixes #3470).

### Previous candidate: 1.9.7rc30
Release candidate 1.9.7rc30 migrates REM to SQLite store v3 (persistent WAL, incremental vacuum, per-record upserts, external-content FTS5 with CJK search, and cached attachment, translation, and research text) and serves a CLI-hosted loopback live reader with gzip compression, native PDF/image/table attachment previews via `/rem/attachment`, bounded idle refreshes, unclipped schedule hour labels, and mobile Today layout fixes (#3469, #3468, #3467). Stable remains 1.9.6. See [candidate notes](docs/releases/1.9.7rc30.md).

- 1.9.7rc30 (REM SQLite store v3 with WAL, incremental upserts, CJK search, and text caches; CLI-hosted live reader with gzip and native `/rem/attachment` previews #3469/#3468/#3467).

### Previous candidate: 1.9.7rc29
Release candidate 1.9.7rc29 splits REM Waiting on You into a tag-grouped list with in-place completion and a focused item console, adds a synchronized Today flipper strip, and self-heals `owner_record()` on notebooks without `.state/map.json` (#3464). Stable remains 1.9.6. See [candidate notes](docs/releases/1.9.7rc29.md).

- 1.9.7rc29 (REM two-screen Waiting on You, Today flipper strip, cross-page obligation deduplication, and `owner_record()` fallback #3464).

### Previous candidate: 1.9.7rc28
Release candidate 1.9.7rc28 adds REM SQLite store v2 queries, Agent Host security gates, first-class `devices` pages, reader performance fixes (#3458, #3453), and the `co teams` Microsoft Teams CLI and `Teams` tool (#3459, #1907). Stable remains 1.9.6. See [candidate notes](docs/releases/1.9.7rc28.md).

- 1.9.7rc28 (REM SQLite store v2, Agent Host security gates, devices category, and reader de-bottlenecking #3458/#3453; Microsoft Teams `co teams` CLI and `Teams` tool #3459/#1907).

### Previous candidate: 1.9.7rc27
Release candidate 1.9.7rc27 updates the REM Today reply workspace. Stable remains 1.9.6. See [candidate notes](docs/releases/1.9.7rc27.md).

- 1.9.7rc27 (review and edit a reply in REM Today, #3446).

### Previous candidate: 1.9.7rc26
Release candidate 1.9.7rc26 for 1.9.7 adds agent mail attachments (#3440). Stable remains 1.9.6. See [candidate notes](docs/releases/1.9.7rc26.md).

- 1.9.7rc26 (send, list, and download agent mail attachments #3440).
- 1.9.7rc25 (REM model groups and safe default migration #3426).

### Previous candidate: 1.9.7rc24
Release candidate 1.9.7rc24 for 1.9.7: a queued page says its place in the night's queue and the pace the night really keeps, and says 今晚 only when it falls inside tonight's run (#3421, #3420); a Today card's time says 已过 once it passes, with a countdown before it and job titles that read as titles, and an organisation's website and connection reasons say only what is true (#3423, #3422). Stable is 1.9.6. See [candidate notes](docs/releases/1.9.7rc24.md).

- 1.9.7rc24 (honest queue position #3421/#3420; card time, countdown, job titles, org site and reasons #3423/#3422).

### Previous candidate: 1.9.7rc23
Release candidate 1.9.7rc23 for 1.9.7: privacy: a line that opens with a privacy mark is curtained in place at 遮敏感 in every section kind; on rc22 such a line showed in full with its raw mark, and a Chinese reader says its own labels in Chinese and shows a page's English as its original (#3416, #3410); once the fix for a stuck page is installed, Today and status say the next round skips it, in local time, over one night window (#3414, #3413); the owner's side of a client organisation is found from what real pages say, so 你这边对接的人 appears on real client orgs (#3415, #3397). Stable is 1.9.6. See [candidate notes](docs/releases/1.9.7rc23.md).

- 1.9.7rc23 (line-leading mark curtained at 遮敏感, Chinese labels #3416/#3410; status after a fix in local time #3414/#3413; owner's side on client orgs #3415/#3397).

### Previous candidate: 1.9.7rc22
Release candidate 1.9.7rc22 for 1.9.7: a tag or search view never scrolls sideways: a privacy curtain's cap is a length, not a width (#3407, #3404); Today says when before how old, says each event once, and fits a phone without a caption running off the card (#3408, #3406, #3379); a facts card keeps a short value whole and its labels speak Chinese (#3409, #3405). Stable is 1.9.6. See [candidate notes](docs/releases/1.9.7rc22.md).

- 1.9.7rc22 (tag/search overflow #3407/#3404; Today time-first and phone fit #3408/#3406/#3379; facts card values and labels #3409/#3405).

### Previous candidate: 1.9.7rc21
Release candidate 1.9.7rc21 for 1.9.7: a draft the page check refused says the page is unchanged, in the owner's words, and what happens next from the night's own retry ledger: 今晚会再试一次, or 已暂停 after N tries (#3398, #2235); one night, one count: Today's 昨夜 heading adds up the curve's own stretches, the side line says 待办, and the Codex line no longer sounds like one task both running and stopped (#3399, #3396); an organisation's connections give the line that links the pair, or say plainly which page names which, and the owner's own people are no longer drawn inside a client's org tree (#3400, #3397); a job that can never be prepared is set aside and the round goes on: a skill page whose skill is no longer installed stopped every background round from 06:15, and Today now says when one error keeps stopping the night (#3403, #3402). Stable is 1.9.6. See [candidate notes](docs/releases/1.9.7rc21.md).

- 1.9.7rc21 (refused-draft line #3398/#2235; one night one count #3399/#3396; org connection reasons #3400/#3397; unpreparable jobs parked #3403/#3402).

### Previous candidate: 1.9.7rc20
Release candidate 1.9.7rc20 for 1.9.7: the tag-page title never carries a privacy mark: a page check refuses one, the page build moves an old mark onto the page's passages once, and a masked page reads 个人事项 1, 2 …, numbered once in the order it was first masked (#3386, #3385); course and team codes read 课程 3900 / 团队 … wherever an organisation's name shows (#3389, #3388); a mail Outlook or Gmail says is gone is asked for once more a day later, then the night stops waiting and says so instead of promising 会再试 (#3393, #3392); Today's night curve carries the whole night, not the last 21 runs, a stuck stretch keeps its own caption and the axis ends after the last run (#3394, #3391). Stable is 1.9.6. See [candidate notes](docs/releases/1.9.7rc20.md).

- 1.9.7rc20 (masked tag titles #3386/#3385; course-code org names #3389/#3388; gone-mail retry truth #3393/#3392; whole-night curve #3394/#3391).

### Previous candidate: 1.9.7rc19
Release candidate 1.9.7rc19 for 1.9.7: the night's sleep curve tells the truth: a parked or stuck stretch draws as 清醒, captioned 卡住 N 分钟 · 已自动跳过, and the phone names the highest level the night reached; the desk title counts what the cards show (#3382, #3379); an uninvestigated WeChat friend's facts card no longer prints the raw WeChat id and says the rest comes with investigation (#3381, #3372); the upgrade backfill is versioned, so the retitle and the first/last-chat fields reach notebooks already backfilled on rc17 (#3380, #3368). Stable is 1.9.6. See [candidate notes](docs/releases/1.9.7rc19.md).

- 1.9.7rc19 (Today curve truth #3382/#3379; WeChat facts card #3381/#3372; versioned backfill #3380/#3368).

### Previous candidate: 1.9.7rc18
Release candidate 1.9.7rc18 for 1.9.7: the night can no longer loop on one task: a tag page that cannot be tagged alone waits instead of raising after the others were written, and a scheduled next parks a task whose input changed (#3377, #3376); Today opens with the night as a sleep curve, the night's work under it and one primary action per card (#3371); a WeChat-only person page says when you last talked, the 90-day count and who wrote last, with the raw WeChat id moved into ⋯ (#3374, #3372); the People filters are labelled 来源 and 标签 and course codes read as names (#3373); `co wechat` and `co rem` help speak to the AI that runs them (#3361). Stable is 1.9.6. See [candidate notes](docs/releases/1.9.7rc18.md).

- 1.9.7rc18 (night loop fix #3377/#3376; Today sleep curve #3371; WeChat person header #3374; People filter labels #3373; CLI help for the AI #3361).

### Previous candidate: 1.9.7rc17
Release candidate 1.9.7rc17 for 1.9.7: WeChat works on an upgraded notebook without waiting for a night run: the first page build backfills each source's chat activity and onboarding record, `co rem map` records them like the night, status counts the pages a source already holds, punctuation-only WeChat names fall back to the remark or 微信好友（无名字 · …1234）, and the People row marks only the minority source (#3369, #3368). Stable is 1.9.6. See [candidate notes](docs/releases/1.9.7rc17.md).

- 1.9.7rc17 (upgrade backfill, map records activity, status counts held pages, junk-title fallback, minority source mark #3369/#3368).

### Previous candidate: 1.9.7rc16
Release candidate 1.9.7rc16 for 1.9.7: REM gets faster and WeChat-complete: the same-person check and the whole-notebook scans run once per build (`co rem status` ~20 s → ~11 s on 1,352 people, #3365); every WeChat friend gets a page, chats are read from the full-text index too, and the People table counts WeChat activity, folds friends without recent chats and labels the id 微信 (#3357, #3346); a wrong-channel reply is rewritten on the thread's own channel and full screen holds send until it is (#3358); every source reports its coverage and Today names what REM can't read with one button (#3354, #3356); opening the reader no longer asks for translation status (#3352); one token sheet for states and motion (#3362); 3D graph fit and search refinements (#3342). Stable is 1.9.6. See [candidate notes](docs/releases/1.9.7rc16.md).

- 1.9.7rc16 (scan perf #3365; every WeChat friend + WeChat activity in People #3357/#3346; wrong-channel redraft #3358; source coverage #3354/#3356; no translate-status on open #3352; token sheet #3362; 3D refine #3342).

### Previous candidate: 1.9.7rc15
Release candidate 1.9.7rc15 for 1.9.7: the agent's page is called the Control Center everywhere (#3336). The Host
serves `.co/control_center.html`, then `.co/dashboard.html`, then a root `dashboard.html`, and `co host` prints a
one-line rename hint when an old name is in use. The snapshot frame is `CONTROL_CENTER_SNAPSHOT`; each one is followed
by an identical `DASHBOARD_SNAPSHOT` for one preview cycle so older O Chat builds keep rendering. The builtin skill is
`control-center`. Stable is 1.9.6. See [candidate notes](docs/releases/1.9.7rc15.md).

- 1.9.7rc15 (Control Center rename: control_center.html, CONTROL_CENTER_SNAPSHOT, control-center skill #3336).

### Previous candidate: 1.9.7rc14
Release candidate 1.9.7rc14 for 1.9.7: owner-facing text names pages instead of raw `[[…md]]` paths and the record
breadcrumb is only as wide as its text (#3338); the knowledge graph is alive, 3D in the live reader with Three.js and
3d-force-graph vendored and served by the Host on first 3D open, and a live, draggable 2D graph on phone and with
reduced motion (#3330); 不是人 works on WeChat-only people from the header ⋯ menu and the map and the night honour
it, verified WeChat accounts are filtered, and the map output labels match their names (#3341). Stable is 1.9.6. See
[candidate notes](docs/releases/1.9.7rc14.md).

- 1.9.7rc14 (pages named not paths and a text-wide crumb #3338; live 3D/2D knowledge graph #3330; 不是人 for WeChat-only people #3341).

### Previous candidate: 1.9.7rc13
Release candidate 1.9.7rc13 for 1.9.7: adding a source onboards it (#3331). `co rem map [people|orgs|projects]
--source NAME [--dry-run]` builds pages from one source without a model; each source declares the kinds it yields
(mail: people and orgs; wechat: people; codex/claude-code: projects) and a kind it does not yield is refused
(#3334). `co rem investigate --source NAME` runs the pages that source reaches, new ones first. `co rem sources add`
maps a source at once, the night re-maps WeChat and any new or widened local source, created pages go first in the
people queue, and `co rem sources` / `co rem status` show each source's map (#3335). Stable is 1.9.6. See
[candidate notes](docs/releases/1.9.7rc13.md).

- 1.9.7rc13 (adding a source onboards it: co rem map --source #3334; auto-onboard and per-source status #3335).

### Previous candidate: 1.9.7rc12
Release candidate 1.9.7rc12 for 1.9.7: the Keys page lists the vault, grouped by site: above 30 keys every site
folds to one row "<site> · N 条", search opens the matching groups, single-entry sites are one-row groups, and a
phone shows a two-line list. co's own keys from `~/.co/keys.env` are grouped by service with settings folded, and a
test pins that no model stage reads `keys/` pages (#3327). Tags render as quiet chips on every page kind: grey
text, a light fill and a hairline border (#3313). Stable is 1.9.6. See [candidate notes](docs/releases/1.9.7rc12.md).

- 1.9.7rc12 (the Keys vault grouped by site #3327; tags as quiet chips #3313).

### Previous candidate: 1.9.7rc11
Release candidate 1.9.7rc11 for 1.9.7: the Today reply card and its full-screen compose, rebuilt to one spec (#3312).
One filled 发送 with the rest under ⋯; the letter reads in full and folds with 展开全文; a line names the message REM
read; ‹ i/n › steps through the cards. Replies keep to the channel the person is reachable on: a draft stored on a
channel they are not on (an Outlook thread drafted as Lark) is refused and offered 改写成邮件. Send shows its state
with undo and retry. Full screen has × top-right and Esc, open questions as clickable chips, and a one-line phone
header. Stable is 1.9.6. See [candidate notes](docs/releases/1.9.7rc11.md).

- 1.9.7rc11 (the reply card and full-screen compose per #3312; honest channels #3324).

### Previous candidate: 1.9.7rc10
Release candidate 1.9.7rc10 for 1.9.7: the Keys page imports with one 一键导入 (Chrome, Edge, Brave, the macOS
Keychain, Apple Passwords via its CSV export, or a CSV), shows a waiting step while the system asks to 允许, and
says why when the REM Host cannot show that prompt, with the one fix; co's own keys from `~/.co/keys.env` are
listed by name. Stable is 1.9.6. See [candidate notes](docs/releases/1.9.7rc10.md).

- 1.9.7rc10 (Keys: one-click import from honest sources, a visible prompt step, keys.env listed).

### Previous candidate: 1.9.7rc9
Release candidate 1.9.7rc9 for 1.9.7: `co discord` as your own account (experimental), system Chrome fallback
that keeps other sessions' tabs, a bare `co host` that no longer stops serving silently, and `co call` that names
the address it signed with. Stable is 1.9.6. See [candidate notes](docs/releases/1.9.7rc9.md).


### Previous candidate: 1.9.7rc8
Release candidate 1.9.7rc8 for 1.9.7: fixes a regression in rc7. rc7 reworded a topic link review from the page
path to its title, and reviews deduped on the question text, so the next night would have proposed every stored
link again (36 became 77 on a clone of a real notebook) and re-asked decided ones. A link review now matches on
its two pages whatever the wording; a pending one takes the new wording, so the stale path questions migrate to
titles; decided links stay as written. Stable remains 1.9.6. See [candidate notes](docs/releases/1.9.7rc8.md).

- 1.9.7rc8 (link reviews dedupe on their pages, not their wording #3292).

### Previous candidate: 1.9.7rc7
Release candidate 1.9.7rc7 for 1.9.7: a reader polish batch (record pages open at one width, a project page's
"in Today" opens the filtered Waiting view, calendar titles clamp, the empty Keys page leads with one-click
import, a topic link review names the page not its file path) and the WeChat upgrade fix — an existing install's
stale wechat source implies consent once keys are captured, and seeding matches the reader's gate, so the night
both seeds and fills WeChat people. Stable remains 1.9.6. See [candidate notes](docs/releases/1.9.7rc7.md).

- 1.9.7rc7 (reader polish batch; WeChat upgrade fix #3289).

### Previous candidate: 1.9.7rc6
Release candidate 1.9.7rc6 for 1.9.7: WeChat is a co rem source that seeds people into the map and the night,
on by default once its keys are captured. Stable remains 1.9.6. See [candidate notes](docs/releases/1.9.7rc6.md).

- 1.9.7rc6 (WeChat seeds people into co rem).

### Previous candidate: 1.9.7rc5
Release candidate 1.9.7rc5 for 1.9.7: the Control Center has an admin section (who joined, Remove/Block, rotate
the invite without a restart, activity, health, log), shown only to admins. Stable is 1.9.6. See
[candidate notes](docs/releases/1.9.7rc5.md).

- 1.9.7rc5 (Control Center admin section).

### Previous candidate: 1.9.7rc4
Release candidate 1.9.7rc4 for 1.9.7: WeChat is a co rem source (read straight from its databases, no local
copies), and the Keys page imports from Chrome/Edge/Brave in one click. Stable remains 1.9.6. See [candidate notes](docs/releases/1.9.7rc4.md).

- 1.9.7rc4 (WeChat in co rem; one-click key import from browsers).

### Previous candidate: 1.9.7rc3
Release candidate 1.9.7rc3 for 1.9.7: `restricted: env` passes named Host variables to the tools, and the
caller as `CO_CALLER_ADDRESS` / `CO_CALLER_TRUST`. Stable is 1.9.6. See [candidate notes](docs/releases/1.9.7rc3.md).

- 1.9.7rc3 (restricted: env and the caller in the environment).

### Previous candidate: 1.9.7rc2
Release candidate 1.9.7rc2 for 1.9.7: `co wechat` just works on WeChat 4.1 for Mac. One command captures every
database's key, the databases open (WAL frames applied), and bare `co wechat` lists your chats with `read` and
`search`. The README shows WeChat, Asana and Obsidian. Stable remains 1.9.6. See [candidate notes](docs/releases/1.9.7rc2.md).

- 1.9.7rc2 (co wechat reads WeChat 4.1 for Mac).

### Previous candidate: 1.9.7rc1
Release candidate 1.9.7rc1 for 1.9.7: a restricted claude-code Host from host.yaml, a Host that refuses a silent
co/ model, provider/model names in /info, and `co obsidian` / `co asana`. Stable is 1.9.6. See
[candidate notes](docs/releases/1.9.7rc1.md).

- 1.9.7rc1 (restricted claude-code Host; no silent co/ model; co obsidian and co asana).

### Previous: stable 1.9.6

Stable 1.9.6, released by the owner's decision: 1.9.6rc48's code. `co init` starts the Host and leaves it
running on macOS, Linux and Windows, and the model is one line in host.yaml: `model: claude-code` answers through a
logged-in Claude Code with no API key (checked on a real Windows 11 PC over the relay in rc43). REM gets the new
desk, a knowledge graph, three privacy levels and hand-offs you can watch; `co send` / `co receive`, `co wechat`,
WhatsApp pairing by code and Windows hosts. The default model is Gemini 4 Hydrogen. See [1.9.6 notes](docs/releases/1.9.6.md).

- 1.9.6 (co init starts the Host; model: claude-code; REM's new desk; files between agents).

### Previous candidate: 1.9.6rc48
Release candidate 1.9.6rc48 for 1.9.6: REM related-page cards show the sentence without the writer's
"Changed:" prefix, and the page foot says Copy the file path instead of printing it. Stable remains 1.9.5.
See [candidate notes](docs/releases/1.9.6rc48.md).

- 1.9.6rc48 (related cards and page foot read cleanly).

### Previous candidate: 1.9.6rc47
Release candidate 1.9.6rc47 for 1.9.6: on a phone, a knowledge or tag page whose linked page is named by a
long question no longer widens the page. Stable remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc47.md).

- 1.9.6rc47 (linked page names wrap on a phone).

### Previous candidate: 1.9.6rc46
Release candidate 1.9.6rc46 for 1.9.6: a Windows background Host counts as running only when it answers, and a
Host the relay refuses stops with the reason. Stable remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc46.md).

- 1.9.6rc46 (Host health on Windows; refused announce stops the Host).

### Previous candidate: 1.9.6rc45
Release candidate 1.9.6rc45 for 1.9.6: on a phone, a finished hand-off's line on Today wraps instead of widening
the page so the phone zoomed out; a claude-code Host names a missing Claude login. Stable remains 1.9.5.
See [candidate notes](docs/releases/1.9.6rc45.md).

- 1.9.6rc45 (Today on a phone no longer zooms out; missing Claude login named).

### Previous candidate: 1.9.6rc44
Release candidate 1.9.6rc44 for 1.9.6: global `co init` on Windows from an elevated shell starts a Host that
can read its profile; with Claude Code logged in it serves `model: claude-code` by default. Stable remains 1.9.5.
See [candidate notes](docs/releases/1.9.6rc44.md).

- 1.9.6rc44 (Windows default Host from an elevated shell).

### Previous candidate: 1.9.6rc43
Release candidate 1.9.6rc43 for 1.9.6: the Windows logon Host starts when co was set up from an elevated
shell, checked on a real Windows 11 PC with `model: claude-code` over the relay. Stable remains 1.9.5. See
[candidate notes](docs/releases/1.9.6rc43.md).

- 1.9.6rc43 (Windows logon Host from an elevated shell).

### Previous candidate: 1.9.6rc42
Release candidate 1.9.6rc42 for 1.9.6: rc40's code, published; rc39 to rc41 were tagged but stopped at the
release checks that run global `co init` under a temporary HOME, which now pass `--no-host`. Stable remains 1.9.5.
See [candidate notes](docs/releases/1.9.6rc42.md).

- 1.9.6rc42 (rc39 to rc41, published).

### Previous candidate: 1.9.6rc41 (not published)
Release candidate 1.9.6rc41 for 1.9.6: rc40's code, published; rc39 and rc40 were tagged but stopped at the
wheel check, which now runs global `co init` with `--no-host`. Stable remains 1.9.5. See
[candidate notes](docs/releases/1.9.6rc41.md).

- 1.9.6rc41 (rc39 and rc40, published).

### Previous candidate: 1.9.6rc40 (not published)
Release candidate 1.9.6rc40 for 1.9.6: everything from rc39, which was tagged but never published, plus
`co init` that skips the background Host and exits 0 on Linux without a systemd user session (containers, CI,
SSH without linger). Stable remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc40.md).

- 1.9.6rc40 (rc39 plus co init on machines without a user service manager).

### Previous candidate: 1.9.6rc39 (not published)
Release candidate 1.9.6rc39 for 1.9.6: `co init` starts the Host and leaves it running (launchd on macOS,
systemd on Linux, a Scheduled Task at logon on Windows); `co host` shows it; the model is one line in
host.yaml (`codex`, `claude-code` or a model name), so a logged-in Claude Code answers through the Host and
O Chat with no API key. The WTF engine requires onionwright 0.0.16, the first with Windows support.
Stable remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc39.md).

- 1.9.6rc39 (co init starts the Host on every OS; model: claude-code; onionwright 0.0.16).

### Previous candidate: 1.9.6rc38
Release candidate 1.9.6rc38 for 1.9.6: REM's rc36 bug-hunt fixes: one header across person, organisation and project pages that says each fact once, organisation names that are never a code or a bare domain, a 不是人 control that moves an assistant out of People, dates in their own sentence's language, no stray space or lowercase after a hidden passage, words at the 13px floor, hex ids left whole inside links, Today that shows an event under way as now and a repeated code error as a bug an update fixes, writers that never call an organisation 实体, and translate and tag that go on past the Codex floor up to a small ceiling. Stable remains 1.9.5. See
[candidate notes](docs/releases/1.9.6rc38.md).

- 1.9.6rc38 (REM rc36 bug-hunt fixes, #3203 #3204 #3206 #3208 #3209 #3210 #3211).

### Previous candidate: 1.9.6rc37
Release candidate 1.9.6rc37 for 1.9.6: a hotfix: scheduled REM turns that reach a tag page are served again, instead of crashing in `_source_view` and leaving the night empty since rc35. Stable remains 1.9.5. See
[candidate notes](docs/releases/1.9.6rc37.md).

### Previous candidate: 1.9.6rc36
Release candidate 1.9.6rc36 for 1.9.6: REM's rc35 bug-hunt fixes: web sources open with their page, Today's side column never pushes the page sideways, the phone agenda folds deadlines into one line per day, a worded translation count, privacy curtains that flow inside a sentence and a terminal that hides private text, and the remaining dates and hex ids said once in the reader's own form. Stable remains 1.9.5. See
[candidate notes](docs/releases/1.9.6rc36.md).

- 1.9.6rc36 (REM: rc35 bug-hunt fixes — web source cards, Today's side column, phone agenda, worded counts, privacy polish, dates and hex).

### Previous candidate: 1.9.6rc35
Release candidate 1.9.6rc35 for 1.9.6: REM's rc34 bug-hunt fixes: an open tab survives an upgrade and lands on the new build, Today's first screen
shows the next events, facts and dates said once, dates in the reader's own form, raw ids as named chips, a compact top
bar, and night stages that drain. Stable remains 1.9.5. See
[candidate notes](docs/releases/1.9.6rc35.md).

- 1.9.6rc35 (REM: rc34 bug-hunt fixes — upgrade-safe tab, Today's first screen, dates and ids, compact top bar, draining stages).

### Previous candidate: 1.9.6rc34
Release candidate 1.9.6rc34 for 1.9.6: REM gets the knowledge graph (a tag links pages; tag pages; `co rem investigate tag`), a closed item
stays closed, three privacy levels in the reader's top bar that cover every place a passage shows, sources that never
open empty, and the hourly bug hunt's fixes. Stable remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc34.md).

- 1.9.6rc34 (REM: knowledge graph, closed stays closed, privacy levels, bug-hunt fixes).

### Previous candidate: 1.9.6rc33
Release candidate 1.9.6rc33 for 1.9.6: `co wechat` reads your own WeChat for Mac history locally, read-only — a
SQLCipher-4 decryption engine (no new dependency, tested against an independent sqlcipher-CLI oracle) with `doctor`,
`key`, `chats`, `decrypt` and `export`. Obtaining the key stays a consented manual step; the schema is revealed, not
assumed. Stable remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc33.md).

- 1.9.6rc33 (co wechat: read your own WeChat for Mac history locally).

### Previous candidate: 1.9.6rc32
Release candidate 1.9.6rc32 for 1.9.6: `co browser` starts headless on Windows in session 0 (OpenSSH logins,
services, scheduled tasks), where a headed Chrome could never show a window and go_to waited 120 s. Together with
rc31's Windows fixes for co rem (timezone, UTF-8, paths, long prompts) and the onionwright install, co runs on a
Windows PC end to end. Stable remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc32.md).

- 1.9.6rc32 (co browser headless in Windows session 0).

### Previous candidate: 1.9.6rc31
Release candidate 1.9.6rc31 for 1.9.6: the calendar is part of Today (a week strip over the day's timeline, under
the cards; no separate Agenda place), record pages read in one 720 px measure with a flat header and an ink accent,
a Keys place whose values live only in the macOS Keychain, tags on every page kind with tag pages, filters and graph
nodes, approve and talk answering in under a second, a Host that moves itself onto a new release, done marks that
survive the night's rewording, and a deleted mail that no longer fails an investigation. Stable remains 1.9.5. See
[candidate notes](docs/releases/1.9.6rc31.md).

- 1.9.6rc31 (calendar in Today; reading measure and ink; Keys; tags everywhere; faster approve and talk).

### Previous candidate: 1.9.6rc30
Release candidate 1.9.6rc30 for 1.9.6: hand-offs to Codex and Claude you can watch and pick up (live steps, a tmux
session, Watch in Terminal, Continue in Codex/Claude; the row turns at the click, a finished run says so with a
summary and offers to draft its reply, failures say why with Retry), enrich that writes like OSINT (career timelines,
organisation pages created and linked both ways), decisions found on the cheap model with translated titles, one
language control in the top bar, a page that lost its Host says so and reconnects, and a person page that leads with
what happened (no open-topics block; a timeline row opens its original). Stable remains 1.9.5. See
[candidate notes](docs/releases/1.9.6rc30.md).

- 1.9.6rc30 (hand-offs you can watch; OSINT enrich; one language control; person timeline first).

### Previous candidate: 1.9.6rc29
Release candidate 1.9.6rc29 for 1.9.6: a source's title in Full memory's Sources opens its original (mail, file,
session) in the side card again (#3134); a calendar event shows how to join (Google Meet, Teams, Zoom named), who
organised it and its notes, with the provider's page a quiet link (#3135); and the Investigate menu and "What
changed" float over every card under the record head. Stable remains 1.9.5. See
[candidate notes](docs/releases/1.9.6rc29.md).

- 1.9.6rc29 (source titles open the original; calendar join links and notes; Investigate popovers on top).

### Previous candidate: 1.9.6rc28
Release candidate 1.9.6rc28 for 1.9.6: the night runs again (a finishing step deadlocked on its own lock; a step
that keeps stalling is held and named; the Codex quota is read outside the sandbox), Investigate can append to a
page already over the length limit (its oldest History moves word for word to an archive), the live reader
recovers after an upgrade (a failed rebuild retries, a dead Host is replaced, the port is kept), a person's reply
policy is one click (以后直接发给他 / 以后先给我看; nothing auto-sent before 07:00; private facts hold), and the
person header is polished. Stable remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc28.md).

- 1.9.6rc28 (night unblocked, append to long pages, live reader recovers, one-click reply policy).

### Previous candidate: 1.9.6rc27
Release candidate 1.9.6rc27 for 1.9.6: the person page's header and profile card are redesigned (#3131's first
slice). Three header lines (name; role · organisation; place · last contact · mail · Today), one action column
(调查, then the translation state), and facts as single-line rows in two balanced columns, with sources one hover
away. Also fixes a private project page that rendered nothing after its first section, and the Investigate menu
running off a phone's screen. Stable remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc27.md).

- 1.9.6rc27 (person header and profile card redesign; private project page crash; phone Investigate menu).

### Previous candidate: 1.9.6rc26
Release candidate 1.9.6rc26 for 1.9.6: REM sprint 22. Today's Send always answers (an unfilled slot is
pointed at, a sent reply says when and to whom with Undo), full-screen writing is a visible button, and the
"more" panel's Codex/Claude actions are a button row. A person's profile card is the first thing under the
name. Full memory opens by itself and its sources are short, named and linked both ways with the lines that
cite them. `co rem investigate PAGE` writes a missing page and appends to an existing one (`--enrich` adds
the web step, `--rewrite` is held for approval, `--undo` reverts), and record pages get one Investigate
button. The calendar draws multi-day events as all-day bars. Stable remains 1.9.5. See
[candidate notes](docs/releases/1.9.6rc26.md).

- 1.9.6rc26 (REM sprint 22: Send feedback, profile card first, sources band, investigate appends).

### Previous candidate: 1.9.6rc25
Release candidate 1.9.6rc25 for 1.9.6: a Windows PC can host. `co host` no longer publishes
link-local 169.254.x addresses and never sends the relay more than its 10 endpoints, so a PC with
disconnected adapters registers; `co call` runs on a Windows host through Git Bash (or `cmd /c`);
the background listener's log is UTF-8. Stable remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc25.md).

- 1.9.6rc25 (Windows hosts: announce within the relay limit, bash via Git Bash or cmd, UTF-8 listener log).

### Previous candidate: 1.9.6rc24
Release candidate 1.9.6rc24 for 1.9.6: three Windows fixes from the first live `co whatsapp` run on
Windows 11. `check` and `consume` no longer crash with PermissionError while a listener runs (the pid
moved out of the locked file into listen.pid); incoming WhatsApp messages are no longer dropped
(timestamps arrive in milliseconds); `consume` talks UTF-8 with its command instead of cp1252.
Stable remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc24.md).

- 1.9.6rc24 (Windows: listen.pid, millisecond WhatsApp timestamps, UTF-8 consume).

### Previous candidate: 1.9.6rc23

Release candidate 1.9.6rc23 for 1.9.6: `co whatsapp listen --phone <number>` prints an 8-character
pairing code to type on the phone under Linked devices, instead of a QR that changes every ~20 s and
has to be seen. Stable remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc23.md).

- 1.9.6rc23 (co whatsapp listen --phone: link by pairing code).

### Previous candidate: 1.9.6rc22

Release candidate 1.9.6rc22 for 1.9.6: when `co browser keyboard_type` or `type_text_by_selector`
cannot paste, the whole text goes in through one CDP `Input.insertText` call, which needs no OS
clipboard (measured on rc21: headless Chrome on Windows over SSH never took the paste and typed 920
of 1,402 characters key by key before the 120 s timeout). The result says whether the text was
pasted, inserted or typed. Stable remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc22.md).

- 1.9.6rc22 (co browser: CDP insert when the paste does not land; the result says how text went in).

### Previous candidate: 1.9.6rc21

Release candidate 1.9.6rc21 for 1.9.6: when `co send` cannot reach the receiver directly, because
its Host is behind a router or not running, a file of up to 10 MB waits on the server for 7 days,
boxed to the receiver so the server never sees its name or bytes, and `co receive` there takes it
from a trusted sender. `co browser keyboard_type` and `type_text_by_selector` paste the text in one
event (measured: a 1,402-character post had 610 characters in when the CLI's 120 s timeout cut it
off); `--human` types key by key. Stable remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc21.md).

- 1.9.6rc21 (co send: small files wait on the server; co browser: keyboard_type pastes).

### Previous candidate: 1.9.6rc20

Release candidate 1.9.6rc20 for 1.9.6: the night's Codex workers run at the reasoning effort the
notebook's config names instead of inheriting the global Codex setting (measured: every worker of
three real nights ran at `max` against a configured `medium`). `co rem catchup` and the scheduled
turn hold one lock, so two runs no longer work the same notebook. A worker turn that times out
parks its page and the round goes on. Each night has shares per stage, and a spent investigation
budget holds only new investigations. Decision pages that admit their own reason is unknown are
refused. Stable remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc20.md).

- 1.9.6rc20 (REM: configured effort reaches the workers; one lock per notebook; a timeout parks one page; nightly shares).

### Previous candidate: 1.9.6rc19

Release candidate 1.9.6rc19 for 1.9.6: `co send <address> <file or folder>` sends files to another
agent's running Host, byte for byte and verified by sha256, and `co receive` lists what arrived. An
interrupted send continues from where it stopped (measured: 5 GiB from a laptop to a mini PC on the
office network, stopped at 1.2 GB and resumed there). Only the receiver's contacts may send, the
bytes never go through the relay, and sealed client sockets no longer offer compression. Stable
remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc19.md).

- 1.9.6rc19 (co send / co receive: files between agents, verified and resumable; no deflate on sealed sockets).

### Previous candidate: 1.9.6rc18

Release candidate 1.9.6rc18 for 1.9.6: found on the owner's Mac, where one scheduled turn ran
`co rem next` three times, each to its ten-minute deadline on the same person's page, and was
recorded as completed. The page is now parked by name and the next call serves other work; a turn
whose last `co rem next` passed its deadline with nothing served or submitted is recorded as failed
and counted in words; the deadline says which step was waited on; and the session window no longer
reads every coding-session log again once one of them has been compressed. Stable remains 1.9.5.
See [candidate notes](docs/releases/1.9.6rc18.md).

- 1.9.6rc18 (REM background: a page that passes the deadline is parked and the round moves on; a turn that only stalled is not completed; the session window reads only changed rollouts).

### Previous candidate: 1.9.6rc17

Release candidate 1.9.6rc17 for 1.9.6: found on the owner's Mac, where every background round had
failed since 2026-11-14. A session that names a folder REM may not read no longer stops the round:
an unreadable folder is not a repository. A turn whose round could not be prepared is recorded as
failed, and `co rem status` and Today say so in words (#3066). Stable remains 1.9.5. See
[candidate notes](docs/releases/1.9.6rc17.md).

- 1.9.6rc17 (REM background: an unreadable folder no longer stops the round; failed turns are recorded as failed).

### Previous candidate: 1.9.6rc16

Release candidate 1.9.6rc16 for 1.9.6: found by opening rc15 on a real notebook. The Organisations
table never prints the not-investigated placeholder as a fact, whichever field or translation
carried it (#3036, #3037); an organisation whose kind is `company` renders; a long location is
clamped to two lines. Stable remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc16.md).

- 1.9.6rc16 (REM reader: no placeholder printed as a fact, company pages render, long locations clamp).

### Previous candidate: 1.9.6rc15
Release candidate 1.9.6rc15 for 1.9.6: the REM reader's Organisations table shows its tree expanded
and reads well on real notebooks (#3037, #3036); «Talk it over» shows its conversation after the
reload that follows it; Today and Projects defects (#3042, #2947) and three fact errors (#2951,
#2952, #2978) are fixed; `lark-oapi` ships with the package (#2985); the reader's Chrome suite is
green (#2868, #3041, #2980). Stable remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc15.md).

- 1.9.6rc15 (REM reader: organisation tree in the table, talk-it-over reply, real-notebook and fact fixes; green Chrome suite).

### Previous candidate: 1.9.6rc14
Release candidate 1.9.6rc14 for 1.9.6: the REM reader's Organisations list is a sortable table like
People (kind, website, location, people known, activity, last contact, units under their parent,
#3037), and an organisation page reads like a page of a book with its structure tree and no to-dos
(#3036, #2992). The rail keeps one Knowledge place (#2996), pages lose their explanatory headings
(#2994), and Projects open on a board by state (#2993). Stable remains 1.9.5. See
[candidate notes](docs/releases/1.9.6rc14.md).

- 1.9.6rc14 (REM reader: organisations as a table and a book page, one Knowledge place, Projects board by state).

### Previous candidate: 1.9.6rc13
Release candidate 1.9.6rc13 for 1.9.6: a Host records every automatic run a contact's message
triggers in `co approvals`, not only the first (#3025), and a revoked requester's running turn stops
before its next tool or model step even after they disconnect (#3026). `co trust add`, `unblock` and
`admin add/remove` name the trust file they changed (#2819). Stable remains 1.9.5. See
[candidate notes](docs/releases/1.9.6rc13.md).

- 1.9.6rc13 (every automatic Host run recorded; a revoked requester's turn stops between steps).

### Previous candidate: 1.9.6rc12

Release candidate 1.9.6rc12 for 1.9.6: `co whatsapp` links again on a fresh install. The pinned
neonize 0.4.3 was refused by WhatsApp at connect ("Client outdated (405)"); the pin is now 0.10.0,
which opens existing sessions without re-pairing, and a 405 now stops the listener with the upgrade
command. A group's history is read when the account is added to it, and `co whatsapp download <id>`
fetches older media (#3028, #2853). `co ai`'s modes and messages say what they do (#2849). Stable
remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc12.md).

- 1.9.6rc12 (WhatsApp connects again; group history; download older media).

### Previous candidate: 1.9.6rc11

Release candidate 1.9.6rc11 for 1.9.6: the REM reader's People page opens on a sortable table (#3017);
with rc10's unannounced REM changes now described — Ignore as a word on every open row and honest
offline snapshots (#3018, #3023), Agenda as a calendar of saved calendar events (#3015), and one-click
translation of every page (#3014). Stable remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc11.md).

- 1.9.6rc11 (People table; Ignore everywhere; Agenda calendar; translate every page).

### Previous candidate: 1.9.6rc10

Release candidate 1.9.6rc10 for 1.9.6: the default model is `co/gemini-4-hydrogen`, the cheapest Gemini 4
model ($1.50/$7.50 per 1M tokens), in Agent, llm_do, transcribe, `co ai` and the built-in subagents.
`co/gemini-3.8-flash` stays selectable as the rollback. Stable remains 1.9.5. See
[candidate notes](docs/releases/1.9.6rc10.md).

- 1.9.6rc10 (Gemini 4 Hydrogen is the default model).

### Previous candidate: 1.9.6rc9

Release candidate 1.9.6rc9 for 1.9.6: one mailbox failure no longer stops REM's night (#2986); Today has
one count and one primary action per card with the closes as words (#2987); record pages lead with open
threads (#2988); drafts, the reader and translation use one rule for the owner's language (#2989); a
non-text research capture is refused by name (#2963); soupsieve past two CVEs (#3008). Stable remains
1.9.5. See [candidate notes](docs/releases/1.9.6rc9.md).

- 1.9.6rc9 (the night survives a mailbox failure; one count on Today; open threads first; one language rule).

### Previous candidate: 1.9.6rc8

Release candidate 1.9.6rc8 for 1.9.6: `co server` describes servers as billed monthly in advance, which
is how oo-api bills them: the first month at create, each next month as it starts, the unused part
refunded at a destroy with a credit note (#2981). 1.9.6rc7 described arrears billing and cannot
create a server. Stable remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc8.md).

- 1.9.6rc8 (co server: monthly, paid in advance).

### Previous candidate: 1.9.6rc7

Release candidate 1.9.6rc7 for 1.9.6: every Today row in the REM reader closes with Mark done, Not now
and Ignore in words, Ignore can stop a bulk sender for good (`.state/ignored-senders.txt`), stale
promises stop counting as people waiting, and the night counts agree (#2977); every record is named by
what it is (#2970); record pages show the record (#2973); the Skills page puts what you use first and
fits on a screen (#2975). Stable remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc7.md).

- 1.9.6rc7 (worded Mark done · Not now · Ignore; ignored senders; real names; Skills on one screen).

### Previous candidate: 1.9.6rc6

Release candidate 1.9.6rc6 for 1.9.6: in the REM reader, Mark done sits in each row's action strip
with Codex, Results, Undo and Talk, and one button beside the day/night switch changes the reader
between 中文 and English (#2955). After an upgrade, `co rem open` uses only a co ai of the installed
version: the Host co rem started before the upgrade is replaced on its own port when no run is in
flight, and any other co ai of another version is left alone and named in one sentence (#2959, fixes
#2937). Stable remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc6.md).

- 1.9.6rc6 (Mark done in the action strip; one-click language; no old server serves the reader).

### Previous candidate: 1.9.6rc5

Release candidate 1.9.6rc5 for 1.9.6: the REM reader's rail shows a picture with its word under each
place, so no place needs a hover to be told apart; Skills moves out of More onto the rail; a window lower
than the rail scrolls the rail; REM has its own sleeping-face mark and an inline tab icon (#2960, fixes
#2953). Stable remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc5.md).

- 1.9.6rc5 (the reader's rail names every place; REM's own mark).

### Previous candidate: 1.9.6rc4

Release candidate 1.9.6rc4 for 1.9.6: in the REM reader, Done, Undo and Skip reach the notebook
whatever the size of its mail version table (past 64 KB they were refused while the page showed them
as saved), and a refused mark says "Not saved" (#2944, fixes #2936). While REM builds a newer render,
the "Updating…" banner goes on the HTML pages only, so /rem/data.json stays JSON and Organisations,
Projects, All records and Skills load (#2954). Stable remains 1.9.5. See
[candidate notes](docs/releases/1.9.6rc4.md).

- 1.9.6rc4 (REM marks saved at any size; deferred pages load while REM updates).

### Previous candidate: 1.9.6rc3

Release candidate 1.9.6rc3 for 1.9.6: on macOS, co's own WTF Browser start and a double-click now open
one profile with one Keychain, so a login made in either is the same login in both (Onionwright
0.0.15, openonion/onionwright#74). Old logins in `~/.onionwright/profiles/browser-owned` are not
moved; sign in once in the app. The WTF Browser.app in /Applications is kept at the build co runs
(#2932). On a phone the REM reader's Send bar now sits on the tab bar with no
gap (#2933). Stable remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc3.md).

- 1.9.6rc3 (one WTF Browser profile for people and co; Send bar docked on a phone).

### Previous candidate: 1.9.6rc2

Release candidate 1.9.6rc2 for 1.9.6: the REM reader's new desk, phase 1 of 3. The shell is an icon
rail with one search pill on a desktop and a floating tab bar on a phone; Today opens on a night
chart, the count of people waiting and one raised reply card whose Send is the only green on the
page; a person's record is a card with their face and a grid of what REM knows. Lists and the other
records keep their 1.9.6rc1 layouts until phases 2 and 3. Stable remains 1.9.5. See
[candidate notes](docs/releases/1.9.6rc2.md).

- 1.9.6rc2 (the new desk, phase 1 of 3: shell, Today and a person's record).

### Previous candidate: 1.9.6rc1

Release candidate 1.9.6rc1 for 1.9.6: on a desktop, Today's open reply shows whole lines of the
letter and nothing overlaps the slot question or the row below. On a phone the letter starts on the
first screen above the Send bar, Send's buttons keep their words whole, and less-used actions wait
under More. Stable remains 1.9.5. See [candidate notes](docs/releases/1.9.6rc1.md).

- 1.9.6rc1 (whole lines on desktop, letter first on a phone, less-used actions under More).

## Previous stable: 1.9.5

Stable 1.9.5. A fresh install works again: typer 0.29.0 (released 2026-11-09) made every `co`
command crash, so typer is capped below 0.29. REM reads each slot's mail while the Codex weekly
floor holds investigation work, and says why a round waits. Nothing in the reader asks you to copy
a command; a page that waited while you typed says "Updates waiting" and keeps your words; a
headless `co claude run` edits files in its folder by default. See [1.9.5 notes](docs/releases/1.9.5.md).

- 1.9.5 (fresh installs work, mail every slot past the floor, no command to copy).

## Previous preview: 1.9.5rc1

Release candidate 1.9.5rc1 for 1.9.5: nothing in the reader asks you to copy a command any more (a
private project gets "Ask Codex to look" in place); a page that waited while you typed says
"Updates waiting" and keeps your typed words; a question to you reads "Have you…", not "Has
you…"; a headless `co claude run` edits files in its folder by default and keeps proxy and
Bedrock/Vertex settings. Stable remains 1.9.4. See [candidate notes](docs/releases/1.9.5rc1.md).

- 1.9.5rc1 (no command to copy, Updates waiting, headless co claude run does the work).

## Previous stable: 1.9.4

Stable 1.9.4 is a hotfix on 1.9.3: the first `co rem open` after upgrading from 1.9.3rc64 could wait
minutes (17 measured) for a rebuild, because rc64's saved-page manifest did not list the file page.
The reader now never waits on a build: any saved page, an older release's included, opens at once
marked "Updating…" and rebuilds behind it; with no page at all it prints progress. A tested tag
also gets its GitHub Release again. See [1.9.4 notes](docs/releases/1.9.4.md).

- 1.9.4 (co rem open never waits on a build).

## Previous stable: 1.9.3

Stable 1.9.3: REM does the work. Overnight it reads new mail at every slot, drafts and holds replies,
sends to people you trust through the 10-minute hold, and runs owed tasks you approved through
`co claude` or Codex. In the reader every unfinished item can be handed to Codex or Claude, or talked
through with them in a conversation that resumes the agent's own session; agent replies render as
safe Markdown; the reviews page answers in place; Today hides empty states; the sidebar keeps one
count and shows the version; `co rem open` serves the last page at once and works on Windows.
Releases publish from the tag's green main Tests run. See [1.9.3 notes](docs/releases/1.9.3.md).

- 1.9.3 (REM does the work).

## Previous preview: 1.9.3rc64

The candidate for stable 1.9.3. REM does the work: owed tasks run through `co claude` or Codex with
Hand to Codex / Hand to Claude on every pending item; direct send for people you trust; no count
caps; translation into the languages you write; four model levels; a designed morning email; the
reader opens at once and moves to the Fuse design (Today, people and organisations as records).
Stable remains 1.9.2. See [candidate notes](docs/releases/1.9.3rc64.md).

- 1.9.3rc64 (tasks run, Hand to Codex/Claude, model levels, morning email, fast open, Fuse design).

### Previous candidate: 1.9.3rc63

1.9.3rc62 republished. rc62 was merged and tagged but never published: its release workflow's
coverage leg (test 3.12) outran the 15-minute backstop at 98% with no failure, so publish was
skipped. That leg now has 25 minutes. Everything in rc62 ships here. Stable remains 1.9.2. See
[candidate notes](docs/releases/1.9.3rc63.md).

- 1.9.3rc63 (rc62 republished; coverage leg timeout).

### Previous candidate: 1.9.3rc62 (tagged, never published)

REM reads new mail at every slot and covers the night; replies to people you trust can go through
the 10-minute hold; Today becomes a front page of who waits and what REM did; projects get a
timeline, list and board; a knowledge graph and topic pages; an opt-in morning message. Approved
owed work is recorded but not run in this version. Stable remains 1.9.2. See
[candidate notes](docs/releases/1.9.3rc62.md).

- 1.9.3rc62 (mail every slot, night schedule, direct send, Today front page, project views, graph, morning message).

### Previous candidate: 1.9.3rc61

Today becomes one card per person with one statement and one green action, a Cmd-K palette and
J/K/E/R keys; organisation and person pages become records, with to-dos left to Today; topics are
named weekly by the summary model and filed only on evidence. Stable remains 1.9.2. See
[candidate notes](docs/releases/1.9.3rc61.md).

- 1.9.3rc61 (Today redesign, records-first organisation and person pages, topics).

### Previous candidate: 1.9.3rc60

The night round gives every owed item an outcome; Approve all with a 10-minute hold; owed work
dispatched to Codex with receipts; People, Organisations, Projects and Sessions redesigned; REM on
the top model with summaries on the small one; scheduled Outlook token provenance fixed. Stable
remains 1.9.2. See [candidate notes](docs/releases/1.9.3rc60.md).

- 1.9.3rc60 (night outcomes, approve all, task dispatch, page redesigns).

### Previous candidate: 1.9.3rc59

Hotfix on 1.9.3rc58: the claim audit demanded a checkpoint for a citation whose original is not in
the archive, so one page task retried every 15 minutes without end; such citations are now named as
unavailable and do not block completion (#2879). Stable remains 1.9.2. See
[candidate notes](docs/releases/1.9.3rc59.md).

- 1.9.3rc59 (hotfix: audit completes with unavailable originals named).

### Previous candidate: 1.9.3rc58

Hotfix on 1.9.3rc57: the promotion validator compared source ids as raw strings, so a mail id
`resolve_sources` had rewritten to its digest form counted as dropped and one page task was refused
on every scheduled retry (#2877). Stable remains 1.9.2. See [candidate notes](docs/releases/1.9.3rc58.md).

- 1.9.3rc58 (hotfix: resolved source ids in the retention check).

### Previous candidate: 1.9.3rc57

Hotfix on 1.9.3rc56 (tagged, never published): offline `co init --yes` spent 80 s in `npm install`
through a dead proxy and the release workflow's installed-wheel check timed out; the installer
fallback now stops when the official installer cannot be downloaded. Stable remains 1.9.2. See
[candidate notes](docs/releases/1.9.3rc57.md).

- 1.9.3rc57 (hotfix: offline init is fast).

### Previous candidate: 1.9.3rc56 (tagged, not published)

Done and Skip decisions persist in the notebook; the reader opens before the notebook is parsed;
one date grammar and plain labels; overrunning scheduled turns end with their process tree and
failures show on Today; `co init` proceeds without a browser login; the drafting skill may say no
reply is needed (#2861, #2864, #2865, #2870). Stable remains 1.9.2. See
[candidate notes](docs/releases/1.9.3rc56.md).

- 1.9.3rc56 (decisions persist; fast open; plain words; steady schedule).

### Previous candidate: 1.9.3rc55 (tagged, not published)

Today is one queue of actions; a reply is shown as the mail it becomes, drafted on the
`rem-reply-draft` skill in the owner's voice with the background beside it, with Send, a full-screen
writer and a Mail/Lark/WhatsApp switch (#2861, #2862). Also attachments (#2832), browser history
(#2831), relationship statistics (#2843), run memory (#2828), tidy (#2833), the sessions page and
`co init` installing Codex (#2844). Stable remains 1.9.2. See [candidate notes](docs/releases/1.9.3rc55.md).

- 1.9.3rc55 (Today is one queue; replies look like mail).

### Previous candidate: 1.9.3rc54

Hotfix: scheduled `codex exec` turns run with network access. On 1.9.3rc53 each one stopped at its first
mail read with a DNS error from Codex's sandbox. Stable remains 1.9.2. See [candidate notes](docs/releases/1.9.3rc54.md).

- 1.9.3rc54 (scheduled codex exec turns reach the network).

### Previous candidate: 1.9.3rc53

Scheduled REM runs through `codex exec` on macOS (#2844, #2856): one ephemeral session per saved time keeps
working across the round, `co init` sets REM up without questions and survives a missing scheduler, basic
contact facts come from the mail itself, and citations open only the cited part of a thread.
Stable remains 1.9.2. See [candidate notes](docs/releases/1.9.3rc53.md).

- 1.9.3rc53 (scheduled REM runs through codex exec).

### Previous candidate: 1.9.3rc52

Scheduled REM keeps working after its saved time (#2814): 15-minute follow-ups continue the
pending task, refusals print what to fix and resume as small repairs, schedule changes no longer
invalidate a pending task, and the claim auditor jumps straight to each cited original.
Stable remains 1.9.2. See [candidate notes](docs/releases/1.9.3rc52.md).

- 1.9.3rc52 (scheduled REM keeps working after its saved time).

### Previous candidate: 1.9.3rc51

REM investigations research beyond the mailbox (#2810): question-driven, with web search, co browser
(never LinkedIn pages), gh and Feishu, verified captures, and pages edited rather than rewritten. The
native schedule no longer loses a slot when next takes longer than the first tool yield (#2812).
--mail limits mailbox consent and OS errors name the file (#2809). Clock-pinned REM tests (#2811).
Stable remains 1.9.2. See [candidate notes](docs/releases/1.9.3rc51.md).

- 1.9.3rc51 (REM researches beyond the mailbox; native slots wait for next).

### Previous candidate: 1.9.3rc50

Fictional people in fixtures, docs and examples (#2804): tests, the docs that ship in the wheel and
source examples no longer use the maintainer's or other real people's names and addresses, and a
test keeps them out. No behaviour change.
Stable remains 1.9.2. See [candidate notes](docs/releases/1.9.3rc50.md).

- 1.9.3rc50 (fictional people in fixtures, docs and examples).

### Previous candidate: 1.9.3rc49

REM audit follow-ups (#2802): a run whose PID was reused after a reboot no longer shows as running,
dates use the notebook zone, merges keep generated blocks and section placement, and status shows
the slot the scheduler will serve. Sync, status and docs say what happened (#2803). A Windows-safe
egress budget test (#2800). Stable remains 1.9.2. See [candidate notes](docs/releases/1.9.3rc49.md).

- 1.9.3rc49 (REM audit follow-ups; clearer sync and status output).

### Previous candidate: 1.9.3rc48

`co rem doctor` (#2798) now names an install command that fixes the running co: on a uv tool it
keeps the receipt's --with packages and --python. The macOS remote-browser-egress CI checks (#2797)
assert timeouts by behaviour with a per-test watchdog instead of a tight wall-clock bound.
Stable remains 1.9.2. See [candidate notes](docs/releases/1.9.3rc48.md).

- 1.9.3rc48 (doctor install advice for uv tools; steadier release checks).

### Previous candidate: 1.9.3rc47

Native REM schedule (#2794): the scheduled Codex session finished about one translation per slot,
and the old round kept every later slot, so no new material was read for days. A new scheduled
slot now logs the old round's untranslated pages as skipped, closes it and starts a fresh round.
Stable remains 1.9.2. See [candidate notes](docs/releases/1.9.3rc47.md).

- 1.9.3rc47 (a new scheduled slot no longer waits on an old round's translations).

### Previous candidate: 1.9.3rc46

REM on Linux (#2790): `co rem start` ran the first batch and then raised "macOS-only" at the
scheduler install, so no Linux notebook ever ran a scheduled slot. Linux with systemd now gets a
user timer that runs `co rem sync --scheduled` every five minutes, like the launchd job.
Stable remains 1.9.2. See [candidate notes](docs/releases/1.9.3rc46.md).

- 1.9.3rc46 (REM schedules on Linux with a systemd user timer).

### Previous candidate: 1.9.3rc45

REM native schedule (#2785): the wake job started Codex hidden, and a hidden Codex does not run
its automations, so a cold start missed every slot; it now opens Codex visible but not in front.
A scheduled `co rem next` that stops at the daily cap leaves a run record (#2786), and the
`co rem` help pages read plainly after `co audit --review` (#2782). Stable remains 1.9.2. See
[candidate notes](docs/releases/1.9.3rc45.md).

- 1.9.3rc45 (wake job opens Codex visible; cap stops recorded; plainer rem help).

### Previous candidate: 1.9.3rc44

REM native path (#2778): `co rem submit` accepted nothing on a real notebook because the
source-view digest followed set iteration order and so differed between the `next` and
`submit` processes; later-in-thread mail is now ordered deterministically. Stable remains
1.9.2. See [candidate notes](docs/releases/1.9.3rc44.md).

- 1.9.3rc44 (native submit accepts what next prepared).

### Previous candidate: 1.9.3rc43

REM hotfix (#2773): on 1.9.3rc42, `co rem tidy`, every scheduled sync and `co rem next` stopped
at once on a notebook whose pages link to a path outside notebook content (a regression from
#2771); tidy now leaves such links alone. Bundled skills added by an upgrade are linked when the
command index refreshes (#2775). Stable remains 1.9.2. See
[candidate notes](docs/releases/1.9.3rc43.md).

- 1.9.3rc43 (hotfix: tidy leaves non-notebook link targets alone).

### Previous candidate: 1.9.3rc42

REM, from the pre-stable code audit (#2754, #2771): writes made by a scheduled round wait
for the notebook lock instead of losing the night to a short owner command; reaching the
daily call cap is recorded as `budget_exhausted` and shown as "daily cap reached", not as a
failure; the same-person stage no longer charges the investigation's spend twice; and an
archive never overwrites an earlier archive of the same record. `co rem logs` reads a run
whose process is gone as interrupted, like `status` (#2769, #2770). Stable remains 1.9.2.
See [candidate notes](docs/releases/1.9.3rc42.md).

- 1.9.3rc42 (audit fixes: lock wait, daily cap, same-person meter, archive overwrite; logs outcome).

### Previous candidate: 1.9.3rc41

REM first run: the consent summary fits one screen (13 lines, the question visible, #2765);
the estimate follows the material actually mapped and an empty map says Nothing to write yet
instead of asking for 71 minutes; skipped sessions say why; co rem show NAME resolves people,
projects, orgs and skills (#2766). Stable remains 1.9.2. See
[candidate notes](docs/releases/1.9.3rc41.md).

- 1.9.3rc41 (one-screen consent; estimate follows material; show by name).

### Previous candidate: 1.9.3rc40

REM: one scheduled sync at a time. A scheduled round claims the whole round, gaps between
model turns included; a second tick that finds a live claim says so in one line and leaves
its slot owed. The same-person stage rechecks both pages under the lock and skips a pair
that vanished instead of ending the run (#2754, #2763). Stable remains 1.9.2. See
[candidate notes](docs/releases/1.9.3rc40.md).

- 1.9.3rc40 (one scheduled sync at a time).

### Previous candidate: 1.9.3rc39

REM: the native Codex Scheduled session does the work itself through `co rem next`
and `co rem submit`; no more Codex sessions started from inside a Codex session, and
the round continues across sessions through a persisted cursor (#2749, #2756). A
scheduler error at the end of `co init` is one line with a `Next:`, and when Codex
does not register the task, launchd keeps the clock (#2758, #2759). Stable remains
1.9.2. See [candidate notes](docs/releases/1.9.3rc39.md).

- 1.9.3rc39 (native next/submit; co init scheduler fallback).

### Previous candidate: 1.9.3rc38

Global `co init` now sets REM up itself: it offers `co auth google` or `co auth microsoft`
when no mailbox is connected, asks once before reading sources, installs upkeep and names
the scheduler, then runs the first notebook build after a `Build the first map now? [Y/n]`
pause at the estimate; `--yes` and non-tty runs create storage only, `--no-rem` skips it
(#2755, closing items 5, 7 and 9 of #2752). Stable remains 1.9.2. See
[candidate notes](docs/releases/1.9.3rc38.md).

- 1.9.3rc38 (co init sets up REM; estimate pause).

### Previous candidate: 1.9.3rc37

`co host` becomes `agent.py` on macOS and Linux instead of starting it as a child, so
`kill`, SIGHUP or a closed terminal stop the agent and free its port; before, an orphaned
`agent.py` kept the port and the next `co host` failed (#2748). Stable remains 1.9.2. See
[candidate notes](docs/releases/1.9.3rc37.md).

- 1.9.3rc37 (stopping co host stops agent.py).

### Previous candidate: 1.9.3rc36

REM: a scheduled run that Codex fires a few minutes before its saved time now
serves that time instead of reporting "not due" and losing it (#2745). Stable
remains 1.9.2. See [candidate notes](docs/releases/1.9.3rc36.md).

- 1.9.3rc36 (REM serves a slot Codex fires a few minutes early).

### Previous candidate: 1.9.3rc35

REM: same-person judgements are their own counted run, in `co rem logs --usage`,
the day's call cap and the week's points; a pair whose judgement fails waits a day
so the pairs behind it are asked (#2743, #2741). Stable remains 1.9.2. See
[candidate notes](docs/releases/1.9.3rc35.md).

- 1.9.3rc35 (REM same-person judgements counted; a failing pair waits a day).

### Previous candidate: 1.9.3rc34

REM: one person on two pages is found and folded. Code finds pages that look
alike, and a model reads both pages and each one's own mail to decide; a yes folds
them and every answer is kept (#2740, #2724). Stable remains 1.9.2. See
[candidate notes](docs/releases/1.9.3rc34.md).

- 1.9.3rc34 (REM same-person pages folded after a model's judgement).

### Previous candidate: 1.9.3rc33

REM: the wake job opens a closed Codex desktop 15 minutes before each scheduled
slot, because Codex may fire a slot a few minutes early (#2738). Rerun
`co rem start` after upgrading. Stable remains 1.9.2. See
[candidate notes](docs/releases/1.9.3rc33.md).

- 1.9.3rc33 (REM wake job opens Codex before the slot).

### Previous candidate: 1.9.3rc32

REM: the daily round refreshes the owner's own page once a day, reading what
they sent since it was last read (#2736, #2720). Stable remains 1.9.2. See
[candidate notes](docs/releases/1.9.3rc32.md).

- 1.9.3rc32 (REM owner page refreshed daily).

### Previous candidate: 1.9.3rc31

Outlook drafts: `send`/`reply --draft`, `co outlook drafts`, `send-draft <#> [--at]`
and `delete-draft <#>`, each refusing anything that is not a draft (#2732). REM:
a limit is stated only when it matters, and filler hedges fail review (#2727);
business-card `1. <text>` Sources open from their citation (#2730); two
people-page tests use one clock (#2731). Stable remains 1.9.2. See
[candidate notes](docs/releases/1.9.3rc31.md).

- 1.9.3rc31 (Outlook drafts; REM filler hedges and business-card sources).

### Previous candidate: 1.9.3rc30

REM accuracy candidate: related-page cards keep their own citations (#2625);
cached translations are reused only when their Sources match the original
(#2718); quote checks keep word boundaries (#2719); overdue obligations stay
open and are counted as overdue, and writers close a thread only on evidence
(#2717); a name shared by several people picks none (#2725); the live reader
reads archived mail once per process and gives mail citations their originals
first (#2716). Stable remains 1.9.2. See [candidate notes](docs/releases/1.9.3rc30.md).

- 1.9.3rc30 (REM citations, deadlines and names say only what their sources say).

### Previous candidate: 1.9.3rc29

Browser repair candidate: on macOS the paid browser runtime asks for Chromium
154.0.8037.100, whose renewals use a distinct Idempotency-Key per period, so a
paid session no longer ends after its first fifteen minutes (#2705). Linux stays
on 154.0.8037.58. Stable remains 1.9.2. See
[candidate notes](docs/releases/1.9.3rc29.md).

- 1.9.3rc29 (macOS paid browser sessions renew past the first period).

### Previous candidate: 1.9.3rc28

REM repair candidate: one failing source no longer stops a sync round; deleted
queued mail leaves the queue and is counted; Outlook reads use immutable ids so
moved mail is still read; failure records keep only the exception class and HTTP
status (#2706). The native schedule installs a launchd job that opens a closed
Codex desktop at saved REM times and leaves a running one alone (#2707). pyasn1
0.6.5 and pypdf 6.21.4 for published CVEs (#2708). Existing native-schedule users
run `co rem start` once to get the wake job. Stable remains 1.9.2. See
[candidate notes](docs/releases/1.9.3rc28.md).

- 1.9.3rc28 (REM source failures continue the round; Codex wake job; CVE bumps).

### Previous candidate: 1.9.3rc27

Backend repair candidate: retain literal quotes inside an extended quotation
only with the same immediately bound originals; restore truly lost introductory
prose above content sections (#2687). The scoped Claude Hook receiver binds its
numeric loopback address without reverse DNS (#2698). Reader templates, global
DNS settings and provider permissions are unchanged. Existing saved pages are
not automatically repaired. Stable remains 1.9.2. See [candidate notes](docs/releases/1.9.3rc27.md).

- 1.9.3rc27 (bound quote retention and resolver-independent Claude bridge startup).

### Previous candidate: 1.9.3rc26

Release-blocking fixes for investigation noise and incomplete local setup (#2696).
Approved REM startup archives older proven internal Codex traces through native
RPC; a read-only history command also offers explicit repair. Personal, pinned,
active and recent chats are retained. Initialization refreshes older installed
bundled skill links, fills missing profile fields and reports invalid metadata.
Stable remains 1.9.2. See [candidate notes](docs/releases/1.9.3rc26.md).

- 1.9.3rc26 (REM internal history repair and complete skill/profile initialization).

### Previous candidate: 1.9.3rc25

Freeze candidate for 1.9.3: rc24 plus one release-blocking fix, the Lark
listener repair (#2691, fixes #2690). History recovery is bounded and runs only
at start and reconnect; a rejected container is skipped instead of aborting
recovery; events that reached the bot but not this listener are reported; chat
reactions, recalls and group events reach the inbox. Nothing else changed. If
rc25 holds up end to end it is promoted unchanged to 1.9.3. Stable remains
1.9.2. See [candidate notes](docs/releases/1.9.3rc25.md).

- 1.9.3rc25 (1.9.3 freeze candidate: rc24 plus the Lark listener fix).

### Previous candidate: 1.9.3rc24

Freeze candidate for 1.9.3. It carries the REM work merged after rc23 (cited
originals through the evidence index, translation repair, owner company scope,
muse new ground, one diary-folder privacy rule), the macOS device Host service
and an `co email inbox --address` ownership check. From rc24 on only
release-blocking fixes land on the 1.9.3 line; if rc24 holds up end to end it
is promoted unchanged to 1.9.3. Stable remains 1.9.2. See
[candidate notes](docs/releases/1.9.3rc24.md).

- 1.9.3rc24 (1.9.3 freeze candidate: REM citation, translation, company-scope and privacy fixes; macOS Host service; inbox address check).

### Previous candidate: 1.9.3rc23

Candidate: generic ASR with a native Python Codex dictation adapter and an
explicit ConnectOnion provider. Existing co configuration selects the provider;
Codex is the default, no external codex-asr command is installed, no fallback
uploads audio to another provider. Long recordings use local FFmpeg windows
and resumable per-part checkpoints with raw text preserved. Short synthesized
English reached both providers; a nine-minute fixture completed two Codex parts.
Real long-meeting and multilingual recognition quality remain unverified.
Stable remains 1.9.2. See [candidate notes](docs/releases/1.9.3rc23.md).

- 1.9.3rc23 (configurable Python ASR, Codex default, long-audio windows and checkpoint resume).

### Previous candidate: 1.9.3rc22

1.9.3rc22 wakes Codex Scheduled after native task adoption, so a running App
Server no longer stands in for an initialized desktop scheduler. Normal-profile
execution, archiving, pause and initialization after a desktop restart have
receipts. Native handover rechecks the same registration before old-clock
teardown; account-managed mutation and exact requested-minute timing remain
unverified. Every initialization entry point also prepares and repairs the local
profile, bundled skill links and command index while preserving custom data.
Stable remains 1.9.2; Python 3.11+ is required. See
[1.9.3rc22 notes](docs/releases/1.9.3rc22.md).

- 1.9.3rc22 (wake native Scheduled after adoption; confirm timer lifecycle; complete and repair all initialization entry points).

### Previous candidate: 1.9.3rc21

1.9.3rc21 moves eligible Codex notebooks on macOS to Codex desktop Scheduled.
The native file must be adopted before an old timer is removed; failed adoption,
failed unload and a running old batch retain the prior clock. The native wrapper
and internal REM conversations archive after completion. The tested desktop uses
its local wall clock; other timezones, headless Macs and other runners retain
launchd with that boundary stated. Status distinguishes configuration, native
adoption, trigger evidence and REM outcomes. Stable remains 1.9.2 and Python
3.11+ is required. See [1.9.3rc21 notes](docs/releases/1.9.3rc21.md).

- 1.9.3rc21 (native Codex REM clock, verified handoff, archival and scheduling diagnostics).

### Previous candidate: 1.9.3rc20

Repeat email setup recognizes an address the account already owns before
checking which domains currently accept new purchases. A closed setup domain
therefore does not hide existing ownership or cause a repurchase. New claims
still follow the cloud's enabled-domain list. Stable remains 1.9.2. See
[1.9.3rc20 notes](docs/releases/1.9.3rc20.md).

- 1.9.3rc20 (recognize owned mailboxes when new domain purchases are closed).

### Previous candidate: 1.9.3rc19

Mailbox setup receives another regression and installation acceptance round.
Signed-out commands and rejected account settings cannot reach a purchase;
reserved domains stay unavailable until enabled by the backend. Existing
multi-address behavior and the account default are unchanged. Stable remains
1.9.2. See [1.9.3rc19 notes](docs/releases/1.9.3rc19.md).

- 1.9.3rc19 (mailbox setup regression and installation acceptance).

### Previous candidate: 1.9.3rc18

The email CLI exposes the existing cloud multi-address API: `co email domains`
reads enabled domain choices and current prices, and `co email setup <alias>
--domain <domain>` shows the price before `--buy` adds another mailbox. Existing
addresses and the selected account default are preserved. Cloud sender
verification and inbound routing have separate operational acceptance. Stable
remains 1.9.2. See [1.9.3rc18 notes](docs/releases/1.9.3rc18.md).

- 1.9.3rc18 (discover hosted domains and add aliases on the same account).

### Previous candidate: 1.9.3rc17

1.9.3rc17 is a backend maintenance release candidate: bounded explicit feedback
processing without new raw material, stricter inherited-claim audit decisions,
and faithful supplied-argument names in tool recovery hints. Synthetic retry
tests record delays instead of waiting. Stable remains 1.9.2; Python 3.11+ and
rc16's dependency floors are retained. No reader redesign or new real-data/native
acceptance is claimed. Publication requires the normal release gates. See
[1.9.3rc17 notes](docs/releases/1.9.3rc17.md).

Tool error hints list the arguments the model supplied before execution strips
the presentation `summary`. A supplied summary is no longer reported as missing;
injected runtime arguments remain excluded. Tool execution, traces and permissions
are unchanged (#2652).

- 1.9.3rc17 (feedback processing, inherited-claim integrity and faithful error hints).

### Previous candidate: 1.9.3rc16

1.9.3rc16 skips stale click-approach waypoints under slow pointer dispatch,
adds an optional local managed-daemon PID pin, and keeps a
project Host from starting an unrelated global handoff watcher. Ordinary
unpinned browser startup remains unchanged. Stable remains 1.9.2; Python 3.11+
and rc15's dependency floors are retained. See
[1.9.3rc16 notes](docs/releases/1.9.3rc16.md).

- 1.9.3rc16 (bounded click pacing and owned browser/Host lifecycles).

### Previous candidate: 1.9.3rc15

1.9.3rc15 preserves Feishu/Lark message kinds, resource references and typed
sender IDs through the inbox and Host. Recovery includes already remembered
conversations after an interrupted first journal write. Stable remains 1.9.2;
Python 3.11+ and all rc14 security dependency floors are retained. See
[1.9.3rc15 notes](docs/releases/1.9.3rc15.md).

- 1.9.3rc15 (keep file references through inbox consumption).

### Previous candidate: 1.9.3rc14

1.9.3rc14 removes the obsolete Paramiko <5 upper bound in the optional Synology
extra, requiring patched Paramiko >=5.1.0. It retains the rc13 security floors
and Python >=3.11 requirement. See [rc14 notes](docs/releases/1.9.3rc14.md).

- 1.9.3rc14 (patch optional Synology Paramiko dependency).

### Previous candidate: 1.9.3rc13


1.9.3rc13 keeps completed REM Codex calls out of active history by archiving their
threads, unarchiving them before explicit resume, and retaining their trace IDs.
Normal interactive calls are unchanged. Native Scheduled migration is not included;
macOS upkeep still uses launchd. See [1.9.3rc13 notes](docs/releases/1.9.3rc13.md).

- 1.9.3rc13 (archive internal REM Codex threads; preserve explicit resume).

### Previous candidate: 1.9.3rc12

1.9.3rc12 is a REM candidate; stable remains 1.9.2. Rounds keep the quotes a page already had and
repair a dropped quote before refusing a round; open threads say who owes whom and keep overdue
promises open; a dropped mail connection no longer stops the first run, and its estimate matches
the release check; the reader's home is a morning brief with Copy prompt and Mark done; docs and
blog posts use invented names only. See [1.9.3rc12 notes](docs/releases/1.9.3rc12.md).

- 1.9.3rc12 (rounds keep what they had).

## Previous preview: 1.9.3rc11

1.9.3rc11 is a REM fix candidate; stable remains 1.9.2. Daily upkeep no longer drops a page's quotes
(it now checks a rewrite against the page it replaces), pronoun repair only touches the owner,
project pages get a quote round, deepen weighs activity above emptiness, and `co rem translate --all --to zh` gives the reader
Chinese page content. See
[1.9.3rc11 notes](docs/releases/1.9.3rc11.md).

- 1.9.3rc11 (upkeep keeps its quotes).

## Earlier preview: 1.9.3rc10

1.9.3rc10 is 1.9.3rc9 with one correction; stable remains 1.9.2. The packaged handoff blog post
told its story with a real person and their business; it now uses a fictional sender. The code is
unchanged. See [1.9.3rc10 notes](docs/releases/1.9.3rc10.md).

- 1.9.3rc10 (the docs ship too).

## Earlier preview: 1.9.3rc9

1.9.3rc9 is a REM candidate; stable remains 1.9.2. Person pages quote people: the quote floor,
first contact, History order and owner pronouns are enforced in code, and mean quotes per person
page rose from 6.8 to 22.4 on notebook copies. Enrich reads long histories period by period, enrich
and muse are judged on the lines they wrote, gathering at 16 workers is about twice as fast, and
the reader shows quotes, quiet citations and the owner's language. A handoff pasted into a
conversation about other work stops and asks for a new one. See [1.9.3rc9 notes](docs/releases/1.9.3rc9.md).

- 1.9.3rc9 (pages that quote people).

## Earlier preview: 1.9.3rc8

1.9.3rc8 is a REM correction-maintenance candidate; stable remains 1.9.2.
Subject changes without retained routing continuity no longer regain the prior
subject's contact dates during promotion. Successful page passes keep the
latest status of each known kind. Neither fix rewrites old saved claims or
establishes visual/product maturity. See [1.9.3rc8 notes](docs/releases/1.9.3rc8.md).

- 1.9.3rc8 (subject corrections survive restoration; status footers stay bounded).

## Earlier preview: 1.9.3rc7

1.9.3rc7 is a maintenance candidate; stable remains 1.9.2. REM excludes its own
Windows drive/UNC task sessions from newly imported context, skill invocation
counts and cached evidence samples (#2318, #2548). It does not repair memories
already derived from internal prompts. See [1.9.3rc7 notes](docs/releases/1.9.3rc7.md).

- 1.9.3rc7 (REM internal Windows tasks stay out of user context).

## Previous preview: 1.9.3rc6

1.9.3rc6 is the sixth 1.9.3 release candidate; stable remains 1.9.2. A handoff addressed to one
agent's mailbox and accepted by another agent (a forwarded link) no longer re-points that name to the
acceptor's key, and names rc5 already re-pointed read as mail contacts again (#2542). See
[1.9.3rc6 notes](docs/releases/1.9.3rc6.md).

- 1.9.3rc6 (a forwarded link no longer takes the name).

## Previous preview: 1.9.3rc5

1.9.3rc5 is the fifth 1.9.3 release candidate; stable remains 1.9.2. `co handoff` is end-to-end
encrypted: `send` seals the handoff on the sender's machine and the key travels after `#` in the
link (`coh4` codes), and after acceptance every message between the two agents is boxed to the other
agent's key. The pasted prompt's install floor is 1.9.3rc5. See [1.9.3rc5 notes](docs/releases/1.9.3rc5.md).

- 1.9.3rc5 (handoffs sealed).

## Earlier preview: 1.9.3rc4

1.9.3rc4 is the fourth 1.9.3 release candidate; stable remains 1.9.2. It fixes `co rem enrich` and
`co rem muse` as rc3 shipped them: a Codex sub-agent finishing no longer ends the main turn, enrich's
reading ledger for a project page includes its coding sessions, GitHub issues and pull requests and
the git log, muse reads the same ledger, and the review gate accepts what the ledger lists. See
[1.9.3rc4 notes](docs/releases/1.9.3rc4.md).

- 1.9.3rc4 (enrich and muse, fixed).

## Earlier preview: 1.9.3rc3

1.9.3rc3 is the third 1.9.3 release candidate; stable remains 1.9.2. `co rem` gains two commands
that deepen one written page: `co rem enrich PAGE` follows the leads the page has not followed
(links, attachments, older threads) and adds what they establish, and `co rem muse PAGE` thinks the
page through in one seven-turn thread, writing only when a question yields an insight. Both go
through investigate's review gate. See [1.9.3rc3 notes](docs/releases/1.9.3rc3.md).

- 1.9.3rc3 (enrich and muse).

## Earlier preview: 1.9.3rc2

1.9.3rc2 is the second 1.9.3 release candidate; stable remains 1.9.2. `co rem` keeps your coding
sessions as Agent sessions: `co rem import sessions` writes one page per Codex or Claude Code
conversation you typed in, with what it produced and its project, and `--summarise` adds a title,
summary, topic tags, outcome and your verified decisions. The reader lists them by topic with one
search and filters. Also reader fixes: one obligation counted once, calm empty states, last night's
runs drawn as stretches, code and paths keep their case. See [1.9.3rc2 notes](docs/releases/1.9.3rc2.md).

- 1.9.3rc2 (Agent sessions).

## Earlier preview: 1.9.3rc1

1.9.3rc1 is the 1.9.3 release candidate; stable remains 1.9.2. This candidate's `co rem` was given a
real first run: a fresh notebook over 180 days of mail and coding sessions. It found pages lost
after their paid turns to the notebook lock, which is fixed; on the fixed code 66 pages were
accepted, none refused, none lost. Person pages lead in three sentences and list what each side
owes; project pages are read from the repository's current line; the reader opens on what is
waiting on you and shows each citation's original beside its line. Includes #2373 (the
maintenance lock on Windows). See [1.9.3rc1 notes](docs/releases/1.9.3rc1.md).

- 1.9.3rc1 (REM you can show).

## Previous preview: 1.9.3b5

1.9.3b5 is a 1.9.3 beta; stable remains 1.9.2. `co rem`'s first run on a real notebook: quotes are
checked against their sources, every person, organisation and project page is audited, contact
facts are the person's own or Unknown, and review repairs a page and removes only refuted
sentences instead of refusing it. Refusals go to one ledger and are retried with a cap. The reader
has one Activity view, `co rem open` serves a live reader that translates a page with co ai, and
pages can be written in the owner's language. Includes #2347 (Claude Code projects after session
preambles). See [1.9.3b5 notes](docs/releases/1.9.3b5.md).

- 1.9.3b5 (REM pages you can trust on the first run).

## Previous preview: 1.9.3b4

1.9.3b4 is a 1.9.3 beta; stable remains 1.9.2. The pasted line, the prompt, the mail and the help texts
said a handoff handed someone a task; they now say it hands them the context of a session (#2523). See
[1.9.3b4 notes](docs/releases/1.9.3b4.md).

- 1.9.3b4 (A handoff is the context of a session, not a task).

## Previous preview: 1.9.3b3

1.9.3b3 is a 1.9.3 beta; stable remains 1.9.2. In a Codex home that had run Codex before, the thread
1.9.3b2 wrote was missing from `/resume` and the app's sidebar: Codex 0.162.1 lists threads from its
state database, which takes in new rollouts only once. Accept now has Codex read the thread by id, which
lists it, and `co handoff done` repeats the line that names it, because a Codex receiver left accept's
copy out of its report. See [1.9.3b3 notes](docs/releases/1.9.3b3.md).

- 1.9.3b3 (The handoff's thread, listed in Codex).

## Previous preview: 1.9.3b2

1.9.3b2 is a 1.9.3 beta; stable remains 1.9.2. A pasted handoff left the sender's conversation out of
every thread: the recipient's Codex held the paste, tool calls and its own summary (#2513). Accept,
run inside Codex or Claude Code, now writes the sender's conversation as a thread of its own, ending
in the report, and says how to open it; `co handoff thread` adds it when a sandbox kept accept out.
See [1.9.3b2 notes](docs/releases/1.9.3b2.md).

- 1.9.3b2 (The sender's conversation, as a thread of its own).

## Previous preview: 1.9.3b1

1.9.3b1 is a 1.9.3 beta; stable remains 1.9.2. The line a handoff's recipient pastes installed
1.9.2b27, because the install floor was not raised for b29 to 1.9.2, so recipients ran without the
1.9.2 permission defaults: on Parrot `co handoff open` worked with full access. The recipient now
installs the release that sent the handoff, and a test holds the floor at each release's own
version (#2512). See [1.9.3b1 notes](docs/releases/1.9.3b1.md).

- 1.9.3b1 (The recipient runs the release that sent it).

## Previous stable: 1.9.2

Stable 1.9.2 hands a coding session to someone else's agent. `co handoff send` drafts it from the
session (Codex, Claude Code, Gemini CLI, opencode, droid, Cursor or Grok), has the sender's own
Codex or Claude Code take out private sentences, masks other people's details, and shows exactly
what leaves before anything is sent; the recipient pastes one line, their agent accepts, works, asks
the sender's agent what the session does not say, and sends the result back as a patch. Neither side
gets more than messages about that handoff (DD-078, trust starts from cost). 1.9.2b31 passed real
runs in the Codex and Claude Code apps in both directions, and Codex to Codex on 1.9.2b30, each
ending with the patch applied on the sender's side with no other step from a person. See
[1.9.2 notes](docs/releases/1.9.2.md).

- 1.9.2 (Hand a session to someone else's agent).

## Previous preview: 1.9.2rc1

1.9.2rc1 is the 1.9.2 release candidate; stable remains 1.9.1. After 1.9.2b31 passed a real
handoff in both directions between Claude Code and Codex, and Codex to Codex, each ending with the
returned patch applied on the sender's side, `co trust list` stops saying a handoff makes a
contact, and the recipient's agent is told its patch holds only its own changes. See
[1.9.2rc1 notes](docs/releases/1.9.2rc1.md).

- 1.9.2rc1 (Both directions, end to end).
- 1.9.2b31 (Nobody gets more than the handoff).
- 1.9.2b30 (From whichever agent you used).
- 1.9.2b29 (Read by your own agent).
- 1.9.2b28 (As you edited it).
- 1.9.2b27 (Only what you approved).
- 1.9.2b26 (Nobody else's details).
- 1.9.2b25 (A note in your own voice).
- 1.9.2b24 (Read it first, then one line).
- 1.9.2b23 (A note from someone you know).
- 1.9.2b22 (Everything arrives with accept).
- 1.9.2b21 (A handoff that opens on what you discussed).
- 1.9.2b20 (A handoff nobody has to babysit).
- 1.9.2b19 (One host, whichever way you start it).
- 1.9.2b18 (A handoff a stranger can start from nothing).
- 1.9.2b17 (A session copy with nothing secret in it).
- 1.9.2b16 (A first handoff mail a stranger can read).
- 1.9.2b15 (Every question answered once, on day thirty-one too).
- 1.9.2b14 (See what your agent did, and for whom).
- 1.9.2b13 (Questions answer themselves).
- 1.9.2b12 (Agents talk through an inbox, not email).
- 1.9.2b11 (A handoff that keeps what you said).
- 1.9.2b10 (A handoff mail you can read on a phone).
- 1.9.2b9 (Use the connectors Codex already has).
- 1.9.2b8 (Paste one prompt to take over a handoff).
- 1.9.2b7 (A first run that does not trip over itself).
- 1.9.2b6 (The second pass goes deeper).
- 1.9.2b5 (Hand a session to someone else's agent).
- 1.9.2b4 (Hand work to someone else).
- 1.9.2b3 (A first run you can read straight away).
- 1.9.2b2 (A first run that loses fewer pages; built, not published).
- 1.9.2b1 (Each pass improves the page, not only grows it).

## Previous stable: 1.9.1

Stable 1.9.1 makes co rem's first run investigate rather than skim. It reads
180 days of mail sixteen pages at a time, fetches two years in the background
and deepens every person with older material, works through large evidence in
rounds that edit the page in place, and ends with decisions and principles.
Person pages lead with contact facts, cited mail opens as a message, and cited
documents open from the page. The public 1.9.1rc1 wheel ran a full 180-day
first run on the owner's real mail in 133 minutes with no lock-wait failures;
six of 338 investigations did not land (five review refusals, one network
timeout). See [1.9.1 notes](docs/releases/1.9.1.md).

- 1.9.1 (A first run that investigates, deepens and edits in place).

## Previous preview: 1.9.1rc1

1.9.1rc1 is the 1.9.1 release candidate; stable remains 1.9.0. After the 1.9.1b5
real first run (all 280 pages in 82 minutes, 55 people deepened, 5 decisions and
a principle), writes of finished work wait up to ten minutes for the notebook
lock and token refreshes two minutes for the credential file. See
[1.9.1rc1 notes](docs/releases/1.9.1rc1.md).

- 1.9.1rc1 (Locks that wait long enough for sixteen workers).

## Previous preview: 1.9.1b5

1.9.1b5 is a 1.9.1 beta; stable remains 1.9.0. A first run builds its coding-
session window once over two years and every page filters it by date, instead
of rescanning whenever a wider window is asked for; the background backfill
reads mail only. See [1.9.1b5 notes](docs/releases/1.9.1b5.md).

- 1.9.1b5 (One session scan per run, whatever the window).

## Previous preview: 1.9.1b4

1.9.1b4 is a 1.9.1 beta; stable remains 1.9.0. A first run scans the local
coding-session window once and shares it across people for half an hour,
instead of re-hashing every transcript for each person behind a lock. See
[1.9.1b4 notes](docs/releases/1.9.1b4.md).

- 1.9.1b4 (Coding sessions scanned once per run).

## Previous preview: 1.9.1b3

1.9.1b3 is a 1.9.1 beta; stable remains 1.9.0. The first pass reads no
attachments (the background backfill fetches and counts them for the deepening
pass), HTTP 429 backs off and retries, and Outlook is read four messages at a
time. See [1.9.1b3 notes](docs/releases/1.9.1b3.md).

- 1.9.1b3 (No network for people in the first pass; throttling waits).

## Previous preview: 1.9.1b2

1.9.1b2 is a 1.9.1 beta; stable remains 1.9.0. The first run's first pass reads
each person's mapped window from disk while four background workers fetch the
rest of two years into the archive; people with older mail are then deepened
from disk. The project writer drops an untraceable citation's lines instead of
refusing the page. See [1.9.1b2 notes](docs/releases/1.9.1b2.md).

- 1.9.1b2 (Local-first first pass, background two-year backfill, deepening; project writer keeps pages).

## Previous preview: 1.9.1b1

1.9.1b1 is the first 1.9.1 beta; stable remains 1.9.0. After the 1.9.1a2 real
180-day first run (84 of 84 people, 14 of 20 projects, every project refusal one
citation), a project page's untraceable citation drops its lines after repairs,
init ends by drawing decisions and principles, a page lists the documents it
cites, init runs 16 pages at a time with one mail pool per mailbox, and the
synthesis round keeps every thread and searches for missing outcomes. See
[1.9.1b1 notes](docs/releases/1.9.1b1.md).

- 1.9.1b1 (One citation is not a page; decisions and principles from init; Documents; 16 workers).

## Previous preview: 1.9.1a2

1.9.1a2 is a preview; stable remains 1.9.0. co rem investigations read a large
page's whole evidence in rounds, each editing the page the last left, with a
reporter's Skill that follows leads and finds how threads ended; a final round
writes one line per thread. Pages are edited, not rewritten. Organisations are
enriched from their own site; project and skill pages are repaired instead of
refused for run citations; attachments are fetched once. The reader shows a
person's contact facts first and opens a cited mail as a message. See
[1.9.1a2 notes](docs/releases/1.9.1a2.md).

- 1.9.1a2 (Investigations in rounds, edited in place, reporter's Skill; contact facts first; mail as a message).

## Previous preview: 1.9.1a1

1.9.1a1 is a preview; stable remains 1.9.0. co rem's first map covers the last
180 days instead of 90, and the reader names its generated files honestly: the
people, project and organisation maps and the skill run reports move from Notes
to a new Run logs category, and `notes/` is shown as AI notes. Existing
notebooks move those files on their next command, and skill pages keep their
links. See [1.9.1a1 notes](docs/releases/1.9.1a1.md).

- 1.9.1a1 (180-day first map; Run logs and AI notes in the reader).

## Previous stable: 1.9.0

Stable 1.9.0 promotes co rem after the 90-day installed-package first-run,
reader, and scheduled-upkeep acceptance recorded in
[the release notes](docs/releases/1.9.0.md). Init investigates every eligible
mapped page without a REM quota cap, reports progress by category, checks model
access before dispatch, and leaves failed work visible. Rewritten coding-session
prefixes remain protected while unaffected sessions continue. Remaining quality
and recovery work is tracked for 1.9.1.

- 1.9.0 (Complete the mapped first run, make progress and upkeep health visible).

## Previous preview: 1.9.0a43

1.9.0a43 makes failed investigations visible on Home, with classified reasons
and a keyboard-accessible route to the run record. Init's overview now explains
that it offers nightly upkeep after source/schedule approval. Public a42 real
init confirmed scheduling, but the five-page writing sample failed with four
timeouts and one model authentication refusal. This preview fixes reporting;
it does not restore model access or establish full historical memory quality.
Stable remains 1.8.10. See [1.9.0a43 notes](docs/releases/1.9.0a43.md).

- 1.9.0a43 (Show failed memory writing on Home and explain init nightly upkeep).

## Previous preview: 1.9.0a42

1.9.0a42 brings the historical contact directory ahead of a long mapped
People roster. On the owner's local real-data reader, its collapsed entrance
moved from y=1314 to y=515 at 390px width, and from y=1067 to y=249 at
1440px width. The published a41 release carried the historical census and
directory, but not this reachability fix. The a41 visual evidence manifest,
missing from its tagged source, is recorded as an append-only documentation
repair alongside a42's own before-and-after evidence. This remains a preview:
the metadata census does not establish the quality of all written memories.
The public a41 wheel also exposed a late-connection failure that discarded
completed mail years; a42 retains those correspondents and marks the remainder
incomplete. Durable checkpointed retries remain in #2298.
Stable remains 1.8.10. See [1.9.0a42 notes](docs/releases/1.9.0a42.md).

- 1.9.0a42 (Keep completed mail years after failure and make the contact directory reachable).

## Previous preview: 1.9.0a41

1.9.0a41 makes historical mail contacts discoverable in the People reader,
forecasts the full mapped first run without model work, and offers the nightly
REM schedule after init's foreground pass. Gmail history uses bounded direct
metadata reads so a connected mailbox is not silently absent from the census.
The reader gains phone-sized contact cards and contained citation tips. This
is a preview: a metadata census is not a verified memory of every person, and
the all-person investigation remains to be measured on the owner's account.
New notebooks now run on Claude Code with Sonnet (`claude-sonnet-5-5`), and
ten first-run workers no longer lock each other out on that runner; saved
configurations keep their runner.
Stable remains 1.8.10. See [1.9.0a41 notes](docs/releases/1.9.0a41.md).

- 1.9.0a41 (Historical contacts, first-run forecast, nightly upkeep, Sonnet default).

## Previous preview: 1.9.0a40

1.9.0a40 labels Skill usage as coding-session matches by invocation name,
separates retained evaluation attempts from those matches, and keeps the
mapped Skill investigation command inside the phone's first screen. Skill
roster links now have full-size touch targets. These are bounded reader and
label changes; saved invocation identities are unchanged. Stable remains
1.8.10. See [1.9.0a40 notes](docs/releases/1.9.0a40.md).

- 1.9.0a40 (Skill usage scope and mapped-page action).

## Previous preview: 1.9.0a39

1.9.0a39 gives cited Skill findings a direct 44-pixel source link beside the
lead statement, keeps keyboard focus visible on the dark lead card, and hides
labelled private finding links when private passages are hidden. The reader
changes presentation only. Stable remains 1.8.10. See
[1.9.0a39 notes](docs/releases/1.9.0a39.md).

- 1.9.0a39 (Skill finding source access on phones).

## Previous preview: 1.9.0a38

1.9.0a38 adds Find and Next match inside long archived REM source excerpts.
The dialog names truncation, and search stays inside the private source
section. Existing saved memories and source bodies are unchanged. Stable
remains 1.8.10. See [1.9.0a38 notes](docs/releases/1.9.0a38.md).

- 1.9.0a38 (Find within long archived sources).

## Previous preview: 1.9.0a37

1.9.0a37 puts a short, source-backed Project purpose on changed Home cards,
keeps each cited purpose source directly openable beside the clipped phone and
desktop preview, and gives the desktop privacy control a 44-pixel target. The
reader changes presentation only; saved memories and sources are unchanged.
Stable remains 1.8.10. See
[1.9.0a37 notes](docs/releases/1.9.0a37.md).

- 1.9.0a37 (Project purpose and source access in the reader).

## Previous preview: 1.9.0a36

1.9.0a36 keeps Outlook HTML mail's paragraph, table-field and participant-role separators in
provider-rendered text. In a synthetic cancellation source, the phone reader
shows event time, reason and follow-up as separate lines; one privately
re-read affected Outlook message went from 8 to 34 lines with the same
non-whitespace characters. Previously retained mail is not rewritten. Stable
remains 1.8.10. See
[1.9.0a36 notes](docs/releases/1.9.0a36.md).

- 1.9.0a36 (Outlook HTML source separators).

## Previous preview: 1.9.0a35

1.9.0a35 places the full-size source action beside the useful lead on written
REM pages and keeps it inside the first 375×812 viewport on the five sampled
page types. Full memory remains visible. Stable remains 1.8.10. See
[1.9.0a35 notes](docs/releases/1.9.0a35.md).

- 1.9.0a35 (phone first-fold source action).

## Previous preview: 1.9.0a34

1.9.0a34 keeps a private parsed window of typed coding-session input so a
scoped investigation checks source changes without rereading every unchanged
transcript in a new CLI process. A 90-day local source-only trial read 4,957
messages in 103.5 seconds, then the same count in 2.1 seconds in another
process. Stable remains 1.8.10. See
[1.9.0a34 notes](docs/releases/1.9.0a34.md).

- 1.9.0a34 (incremental scoped session reading across CLI runs).

## Previous preview: 1.9.0a33

1.9.0a33 leaves first contact unknown when the earliest retained reply points
to an earlier exchange, and keeps the People index tied to explicit page facts.
It aligns first-run cost and quota guidance with measured samples and configured
limits, and runs release building beside the test matrix while keeping
publication gated on both. Stable remains 1.8.10. See
[1.9.0a33 notes](docs/releases/1.9.0a33.md).

- 1.9.0a33 (Person first-contact provenance, first-run cost guidance, release latency).

## Previous preview: 1.9.0a32

1.9.0a32 keeps Skill invocation names stable across investigations, opens the
full bounded cited run part and local artifacts in the owner-only reader, and
separates an intended Skill outcome from observed output. Stable remains
1.8.10. See [1.9.0a32 notes](docs/releases/1.9.0a32.md).

- 1.9.0a32 (Skill source access, artifact-grounded findings, stable Skill identity).

## Previous preview: 1.9.0a31

1.9.0a31 checks Project claims against retained originals before a page is
replaced, adds a deliberate retry for refused pages, and improves the reader's
first screen. It includes the full-cohort concurrency work tagged as a30.
Stable remains 1.8.10. See [1.9.0a31 notes](docs/releases/1.9.0a31.md).

- 1.9.0a31 (Project source audit, explicit retry, reader evidence clarity).

## Previous tag: 1.9.0a30

1.9.0a30 implements full-cohort concurrent onboarding and CLI investigations,
running across a 10-worker thread pool with thread-safe client isolation and
zero dry-run capping. Stable remains 1.8.10. See
[1.9.0a30 notes](docs/releases/1.9.0a30.md).

The a30 release workflow failed before publishing GitHub Release or PyPI;
[#2253](https://github.com/openonion/connectonion/issues/2253) tracks the
order-sensitive concurrent fetch test. The a30 tag remains unchanged.

- 1.9.0a30 (full-cohort onboarding, 10-worker thread pool, thread-safe mail client isolation).

## Previous preview: 1.9.0a29

1.9.0a29 brings the mapped page's investigation action into the phone's first
screen, explains what a mapped project does and does not yet know, and makes the
phone privacy action easier to tap. Stable remains 1.8.10. See
[1.9.0a29 notes](docs/releases/1.9.0a29.md).

- 1.9.0a29 (mapped first-screen action, honest project lead, phone privacy target).

## Previous preview: 1.9.0a28

1.9.0a28 implements context over control in `co rem investigate`:
pre-authorizes local search and shell tools upfront, supplies live project
repository paths, and records full audit provenance. Stable remains 1.8.10. See
[1.9.0a28 notes](docs/releases/1.9.0a28.md).

- 1.9.0a28 (context over control, live repository paths, full investigation provenance).

## Previous preview: 1.9.0a27

1.9.0a27 keeps institutional and service desk correspondents out of `people/`
and requires project evidence before dated scratchpad folders or prompt
fragments enter `projects/`. Stable remains 1.8.10. See
[1.9.0a27 notes](docs/releases/1.9.0a27.md).

- 1.9.0a27 (#2201, #2202; institutional correspondents and project entry gate).

## Previous preview: 1.9.0a26

1.9.0a26 makes written REM notebooks faster to reopen, clarifies that existing
memories remain available when background updates are off, and checks that the
package's preview install command matches the version being shipped. The full
CLI help audit now runs once per test workflow. Stable remains 1.8.10. See
[1.9.0a26 notes](docs/releases/1.9.0a26.md).

- 1.9.0a26 (#2214, #2215, #2216, #2218; reader speed, status copy, release guidance).

## Previous preview: 1.9.0a25

1.9.0a25 makes a completed `co rem init` source map visible on the reader's
first screen, reconciles held People counts, and keeps the Last contact heading
legible on a real large phone roster. A new map aggregates each person's first
and last mail dates across addresses; mapped-only notebooks render much faster.
Stable remains 1.8.10. See [1.9.0a25 notes](docs/releases/1.9.0a25.md).

- 1.9.0a25 (#2205, #2210, #2211, #2212; first-map reader and date fixes).

## Previous preview: 1.9.0a24

1.9.0a24 adds `co rem merge KEPT OLD` to fold duplicate pages and preserve
aliases. Written sections are merged, citations are renumbered, OLD is archived,
and references across all pages are relinked. Stable remains 1.8.10. See
[1.9.0a24 notes](docs/releases/1.9.0a24.md).

- 1.9.0a24 (#2200; manual page merge and alias relinking).

## Previous preview: 1.9.0a23

1.9.0a23 clarifies map-derived contact dates in the reader and keeps table
headers visible beside the sticky Name column during horizontal scroll on
mobile. When a person note lacks a confirmed contact date, the reader shows the
mapped email date with an explicit source label, explains the distinction in
expanded Facts, and preserves readable headers beside the sticky Name column
during horizontal scroll on 375px screens. Stable remains 1.8.10. See
[1.9.0a23 notes](docs/releases/1.9.0a23.md).

- 1.9.0a23 (#2199, #2205; map-derived contact dates and mobile table header visibility).

## Previous preview: 1.9.0a22

1.9.0a22 leads project pages with a current, source-backed finding when one is
supported; otherwise it shows the sourced project purpose and says current
work is unknown. The full statement stays visible on phones. Partial session
coverage, private-mode
placeholders and per-source navigation make the rendered page's limits easier
to see. Accepted explicit investigations retain the live coding inputs they
cite even when the older map did not archive them. Skill pages use retained
originals for cited instructions and runs. A 730-day discovery trial
found more historical pages but took 16.5 minutes before model writing; the
default remains 90 days while [#2176](https://github.com/openonion/connectonion/issues/2176)
tracks a resumable, affordable path. Stable remains 1.8.10. See
[1.9.0a22 notes](docs/releases/1.9.0a22.md).

- 1.9.0a22 (project insight and source navigation, partial coverage, live-session citations).

## Previous preview: 1.9.0a21

1.9.0a21 opens Full memory and its citations without a disclosure click. On
phones the original note precedes auxiliary Facts and Usage, source jumps and
privacy controls have been rechecked, and the mobile rail shows its snapshot
state with larger navigation targets. Project pages lead with a lasting
Pattern finding when present. REM's routine investigation budget rises to 35
points of the Codex week and stops at 90% used; the first-run target is
advisory. Historical correspondent discovery and whole-notebook usefulness
remain open. Stable remains 1.8.10. See
[1.9.0a21 notes](docs/releases/1.9.0a21.md).

- 1.9.0a21 (visible full memory, mobile reader review, higher REM budget).

## Previous preview: 1.9.0a20

1.9.0a20 corrected the reader's visible co rem labels: the morning overview,
recall prompt, empty states and source dialogs use the command name. The
private reader's data and signed protocol are unchanged. The paired O Chat
fix opens bookmarked notes inside the sandbox, while the docs sample uses
current labels and keeps trial installation steps clear of promotions.
Stable remains 1.8.10. See [1.9.0a20 notes](docs/releases/1.9.0a20.md).

- 1.9.0a20 (reader labels found by independent rendered-page review).

## Previous preview: 1.9.0a19

1.9.0a19 completes the public co rem rename. Live reader links open
`/<address>/rem`; the deployed O Chat reader redirects old `/wiki` links.
The README introduces co rem and pins this opt-in preview without allowing
pre-release dependencies. The homepage and docs use the same command name.
Signed reader messages and existing notebook migrations remain compatible.
Stable remains 1.8.10. See [1.9.0a19 notes](docs/releases/1.9.0a19.md).

- 1.9.0a19 (#2148; canonical co rem reader URLs, shared branding and README introduction).

## Previous preview: 1.9.0a18

1.9.0a18 gives REM's first-run owner page a source-backed change of decision
and a visible next step. The full pass receives bounded excerpts from the
owner's dated coding messages, including items used by the quick pass. The
reader puts the owner change and next step first and links cited project
mentions. A fresh private five-day init completed both passes; the owner page
had three cited Insight bullets and six internal links. This is one AHA slice,
not completion of the owner-page or REM maturity gates. Stable remains 1.8.10.
See [1.9.0a18 notes](docs/releases/1.9.0a18.md).

- 1.9.0a18 (#2128, #2130; owner decision evidence, reader hierarchy and fact citation reliability).

## Previous preview: 1.9.0a17

1.9.0a17 gives REM's first written project page bounded, separately citable
local repository evidence and removes unsupported optional fields. A private
five-day candidate init wrote one project page with 14 headings, one `Unknown`
fields and three cited Insight bullets. This is a project-page quality slice;
cross-page links and owner-page history remain open. Stable remains 1.8.10.
See [1.9.0a17 notes](docs/releases/1.9.0a17.md).

- 1.9.0a17 (#2122; project-page evidence and density).

## Previous preview: 1.9.0a16

1.9.0a16 bounds Gmail API reads and avoids fetching message headers in a full
listing window that REM must split. A real 90-day first run listed and archived
3,202 messages, then completed all 36 selected pages with citations. Stable
remains 1.8.10. See [1.9.0a16 notes](docs/releases/1.9.0a16.md).

- 1.9.0a16 (Gmail first-run scan reliability and performance).

## Previous preview: 1.9.0a15

1.9.0a15 keeps REM's first-run project count consistent with the map shown
before model work. Session folders discovered afterward remain candidates;
only mapped projects enter the first-run writing queue. The larger project
eligibility and overnight-memory issues remain open. Stable remains 1.8.10.
See [1.9.0a15 notes](docs/releases/1.9.0a15.md).

- 1.9.0a15 (#2079; first-run project map consistency).

## Previous preview: 1.9.0a14

1.9.0a14 makes REM's first run investigate the owner's page and a selected
recent cohort of people, projects and related organizations by default. The
20% weekly allowance target is advisory; the selected investigation can finish
beyond it, subject to the configured safety floor. It carries parallel-run
reliability fixes, two-year person searches and privacy labels in the reader,
alongside the connected memory reader from 1.9.0a13.
The first-run estimate now counts both owner turns and parallel tail latency.
Stable remains 1.8.10. See [1.9.0a14 notes](docs/releases/1.9.0a14.md).

- 1.9.0a14 (#1943, #1972, #2008, #2040; first-run investigation and privacy labels).

## Previous preview: 1.9.0a13

1.9.0a13 turns the REM snapshot into a connected, task-first reader: compact
record views, source-aware links, open threads, archived source and conversation
drilldown, and cited field changes kept distinct from page rewrites. The
read-only snapshot remains an opt-in preview; stable is 1.8.10. See
[1.9.0a13 notes](docs/releases/1.9.0a13.md).

- 1.9.0a13 (#2060, #2065, #2066, #2096, #2098, #2103–#2107; connected reader preview).

## Earlier preview: 1.9.0a12

1.9.0a12 repairs local REM snapshot opening on Windows. The reader writes a
private temporary file and replaces the predictable snapshot name without
opening a planted link's target. Its Windows CI checks `co rem open` twice from
an installed wheel outside the source checkout. It carries the morning reader
introduced in 1.9.0a11. Stable remains 1.8.10. See
[1.9.0a12 notes](docs/releases/1.9.0a12.md).

- 1.9.0a12 (#1941, #2101; Windows reader snapshot and installed-wheel gate).

## Previous preview: 1.9.0a11

1.9.0a11 makes the overnight memory the first screen of the REM reader. It
shows current context from pages touched by the latest pass, an explicit
cross-page link, and a recall prompt from an older page. Open threads remain
visible while run counts move into a disclosure. The ranked audit records ten
product and design problems; this preview is a first slice, not their closure.
The reader remains an offline, read-only snapshot, and a changed page is not
presented as a newly discovered fact. Stable is 1.8.10. See
[1.9.0a11 notes](docs/releases/1.9.0a11.md).

- 1.9.0a11 (#2065, #2066, #2095, #2096, #2097, #2098; product audit).

## Previous preview: 1.9.0a10

1.9.0a10 is the first published preview of the redesigned REM reader. It
includes the a9 reader, terminal and SQLite work, plus cited Facts and Insight
written by investigation (#2068), the owner's identity and project fixes
(#2078, #2079), and the 1.8.10 features forward-ported to main (#2086).
The REM runner now loads each stage Skill once rather than repeating its core
inside the task arguments (#1972). Desktop and 390px phone screenshots of the
reader were reviewed. Stable is 1.8.10. See
[1.9.0a10 notes](docs/releases/1.9.0a10.md).

- 1.9.0a10 (#1972, #2068, #2078, #2079, #2086; includes a9's unpublished changes.)

## Stable line: 1.8.10

1.8.10 is the published stable patch carrying `co linear`, `co canny`, Slack
reads, and `environment.setting()` from the reviewed 1.8 work (#2087, #2088).
See the [v1.8.10 GitHub release](https://github.com/openonion/connectonion/releases/tag/v1.8.10).

- 1.8.10 (#2087, #2088).

## Unpublished preview tag: 1.9.0a9

1.9.0a9 is the redesign the owner asked for: the reader opens on the night
(what the last pass read and rewrote) and on what is owed; People, Orgs and
Projects are sortable sheets (#2064); a person page opens on its lead, Insight
and a cited Facts panel (#2065 critique); `co rem status` and the other results
have a designed terminal layout; and the notebook keeps a SQLite index beside
its pages (#2067). Pages got leaner: person pages only for people the owner
corresponds with (381 → 85 on the owner's notebook, #2057), History as eight
dated milestones (#2059), no lines about the tool itself (#2058), names linked,
pages in English (#2060), and evidence a month per file (Corin 2.77M → 1.48M
input tokens, #2080). Stable is 1.8.9. See [1.9.0a9 notes](docs/releases/1.9.0a9.md).

- 1.9.0a9 (#2064, #2065, #2067, #2054, #2057, #2058, #2059, #2060, #2080; terminal design #2070.)

## Previous preview: 1.9.0a8

1.9.0a8 fixes what 1.9.0a7's acceptance run on a copy of the owner's notebook
found. Every one-page turn is told the page's size and the 20k limit, and a
refused investigation waits for new mail instead of being retried on the same
mail (643k and 933k tokens in a7) (#2041); the queue counts a page written by
sync as read (#2046); investigations read the mail an unfinished init archive
already saved (#2042); every run's tokens land in a usage stage (#2043); sync
ends on a short summary, not a field dump (#2044); and the weekly investigation
budget moves: a point is a million fresh tokens when Codex's whole-percent
meter does not (#1990). Stable is 1.8.9. See
[1.9.0a8 notes](docs/releases/1.9.0a8.md).

- 1.9.0a8 (#2041, #2042, #2043, #2044, #2045 in part, #2046, #1990.)

## Previous preview: 1.9.0a7

1.9.0a7 fixes what 1.9.0a6's acceptance run on a copy of the owner's notebook
found. A project page refused for its size waits for newer messages instead of
spending ~260k tokens on the same refusal every sync, and its prompt states the
size and the 20k limit (#2026); the owner's page names the owner's recent
projects and never treats Claude Code or Codex as a person (#2027); tidy cites
what it folds (#2028); a company writing as itself is a service (#2031); a
stalled init mail archive is reported and resumed by the next sync (#2035); the
daily cap is 50 calls, the owner's choice (#2032). Stable is 1.8.9. See
[1.9.0a7 notes](docs/releases/1.9.0a7.md).

- 1.9.0a7 (#2026, #2027, #2028, #2029, #2030, #2031, #2032, #2033, #2034, #2035.)

## Previous preview: 1.9.0a6

1.9.0a6 fixes the two things 1.9.0a5's acceptance run on a copy of the owner's
notebook found broken: a Gmail date with no timezone stopped `co rem
investigate me` and the first run's first page, because one bad item ended the
whole gather (#2013); and daily maintenance refused every page not yet
investigated, spending 290k tokens to change nothing, because the "no
placeholder left" rule from #2011 applied to it (#2014). Also: a same-day
re-investigation of already-cited mail calls no model (#2015), the owner page is
rewritten rather than appended (#2017), services and mail providers make no
pages (#2018), and a page cannot grow past 20k characters (#2019). Stable is 1.8.9. See
[1.9.0a6 notes](docs/releases/1.9.0a6.md).

- 1.9.0a6 (#2013 naive Gmail dates read as UTC, one unreadable date skips its mail; #2014 the placeholder rule applies only to a page's own investigation; #2015 already-cited mail is not new; #2016 per-stage seconds; #2017 owner page rewritten not appended; #2018 tidy after the map, wider service rule, mail providers never orgs; #2019 20k growth refused.)

## Previous preview: 1.9.0a5

1.9.0a5 gives every co command one look and makes the audit check it (#1997):
a shared palette, a styled Next line, colour only in a terminal, and a
`co audit` look rule that runs each page twice and fails a page that is plain
in a terminal, coloured in a pipe, or worded differently. `co rem status` is a
dashboard and `co rem init` shows progress (#1996). The first run now writes
your whole page, the 3 people you wrote to most in the last 14 days, and your
recent projects, stopping at 5 points of the Codex week. Stable is 1.8.9. See
[1.9.0a5 notes](docs/releases/1.9.0a5.md).

- 1.9.0a5 (#1996, #1997; first run capped with one estimate from real runs, owner page spec and name, no placeholder left in a written page (#2011); one census, truthful status, upgraded notebooks tidied (#2010, #1999); the look checked as a terminal shows it (#2009); maintain under 15k (#2006); urllib3 2.8.0 (#2007).)

## Previous preview: 1.9.0a4

1.9.0a4 fixes what running 1.9.0a2/a3 on the owner's real notebook found
(#1974 and the acceptance run's #1981–#1987). Pages are no longer stamped
investigated when nothing about the subject was read, and an empty window
since the last investigation calls no model; one people queue puts the owner
and two-way correspondents first, with vendors and services out; one bad
citation drops one line, not the page; a person page opens on who they are to
you, what is open and the last contact, with coverage off the page; a skill is
one catalog page with its use counted; worktrees fold into their repository;
co rem reads what the owner typed in Codex Desktop (774 messages that were
dropped); org investigations work again. Stable is 1.8.9. See
[1.9.0a4 notes](docs/releases/1.9.0a4.md).

- 1.9.0a4 (#1974 A/B/C, #1978, #1981–#1985, #1987; tests that read the clock, cwd or an installed connectonion made independent of them.)

## Previous preview: 1.9.0a3

1.9.0a3 is 1.9.0a2 as it was meant to ship. The v1.9.0a2 tag was pushed but
never published: its release run failed one test that assumed it was not near
midnight UTC (it ran at 00:08 UTC), so nothing reached PyPI. 1.9.0a3 carries
a2's content, the co rem rename and the first-run work, that test pinned to a
fixed noon, and fixes from a real-notebook run: whole-address handles (#1954),
instructions ~15k per turn (#1960), task folders scrubbed (#1958), the
schedule checked against its notebook (#1964), worktree ordering (#1955), the
daily cap named (#1957), one prompt per subject reading only what is new with
pages kept near 15k (#1956), and org pages searched by domain (#1963). Stable is 1.8.9. See
[1.9.0a3 notes](docs/releases/1.9.0a3.md) and, for the content,
[1.9.0a2 notes](docs/releases/1.9.0a2.md).

- 1.9.0a3 (a2 published; people-pages test pinned to a fixed clock; #1954 #1955 #1957 #1958 #1959 #1960 #1962 #1964 #1956 #1963.)

## Unpublished preview: 1.9.0a2


1.9.0a2 is the second preview of the 1.9.0 line. The personal notebook is now
**co rem** everywhere (#1932): `co rem`, `connectonion.rem`, `~/.co/rem`. The
first `co rem` moves a `~/.co/wiki` notebook and replaces a schedule still
running `co wiki`; `co wiki` itself runs nothing, exits 2 and names the co rem
command until 1.10. Also: nameless addresses the owner never wrote to are held
for review (#1844); a night with nothing new calls no model and a page that has
read its material gets no turn (#1846); `config set model` measures the model's
tier instead of reading its name (#1847). The first run is one command that
prints your page and then writes it and your recent projects; people are
investigated recent first from new mail only; the daily round finishes once
and follows what is new (#1943, #1946-#1951); a help page moves nothing.
Stable is 1.8.9. See
[1.9.0a2 notes](docs/releases/1.9.0a2.md).

- 1.9.0a2 (rename to co rem with folder, schedule and variable migration and a co wiki tombstone; held-for-review addresses; quiet nights; measured agent/summary tier; one-command first run, project pages from own messages, workspace attribution, people recent-first, daily split; --help carries nothing over.)

## 1.9.0a1

1.9.0a1 is the first preview of the 1.9.0 line, where the personal notebook
(being renamed co rem, #1932) becomes long-term supported. Investigation
searches evidence files instead of summarising all material first (#1850);
every Wiki Skill keeps rules only, holding a one-page turn under 15k
characters (#1851); `co wiki list people` is ordered by mail (#1670);
investigation reads chosen WhatsApp chats (#1625). Stable is 1.8.9. See
[1.9.0a1 notes](docs/releases/1.9.0a1.md).

- 1.9.0a1 (evidence directory instead of digests; rules/rationale split with a 15k test and per-stage size in logs --usage; org page-kind fix; list order; WhatsApp in investigate.)

## 1.8.9

1.8.9 is the stable release of the 1.8.9 line: 1.8.9b23 unchanged, released as
stable. The Personal Wiki and the other experimental commands ship labelled
as such; the Wiki's long-term support target remains 1.9.0. See
[1.8.9 notes](docs/releases/1.8.9.md).

- 1.8.9 (stable: b23's code; Development Status Production/Stable.)

Earlier in this line:

1.8.9b23 adds a conditional short-reference question to `co audit --review`:
when a command acts on a listed item, its help should show how to select that
item without copying a long opaque ID or full name (#1927). Commands without
listed items are not penalized. The OneNote number journey from b21 and the
installed-CLI audit repair from b22 are included. Stable remains 1.8.8. See
[1.8.9b23 notes](docs/releases/1.8.9b23.md).

- 1.8.9b23 (terminal audit model review checks whether listed items have a
  short selector; no change to OneNote's existing numbered navigation.)

## Previous preview: 1.8.9b22

1.8.9b22 repairs `co audit` for commands installed with `pip --user`: the
auditor still isolates HOME and cwd, but preserves the Python user-package
location so the CLI can print its help (#1920). This restores
`co audit co onenote` on the owner's installed b21-style environment. Stable
remains 1.8.8. See [1.8.9b22 notes](docs/releases/1.8.9b22.md).

- 1.8.9b22 (user-site installed command help remains importable during an
  isolated terminal audit.)

## Previous preview: 1.8.9b21

1.8.9b21 makes OneNote usable without copying a section or page ID: `co
onenote ls` numbers sections, `co onenote pages 2` numbers that section's
pages, and `co onenote read 1` opens a page. Numbers are short-lived and bound
to the Microsoft account and listing kind; a numbered create confirms its
target (#1915). Stable remains 1.8.8. See
[1.8.9b21 notes](docs/releases/1.8.9b21.md).

- 1.8.9b21 (OneNote numbered notebook-to-page navigation, recent pages on the
  bare command, pinned row lists, guarded numbered create and terminal audit.)

### Earlier preview: 1.8.9b20

1.8.9b20 is an opt-in preview after 1.8.9b19. OneNote works on a personal
Microsoft account: the consent also asks for `Notes.ReadWrite`, the only
OneNote scope outlook.com accepts, and a refusal says why instead of
"authorization expired" (#1910, oo-api v0.1.26). `co slack` joins the
experimental inbox providers beside `co discord` and `co telegram` (#1909), and
a Google library's Python 3.10 notice no longer prints above every command.
Stable is 1.8.8. See [1.8.9b20 notes](docs/releases/1.8.9b20.md).

- 1.8.9b20 (OneNote accepts Notes.ReadWrite or Notes.ReadWrite.All; a 401 without Notes.ReadWrite names the personal-account cause; OneNote waits 60 s, a network failure is a sentence not a traceback, U+FFFC becomes a line break; experimental co slack over Socket Mode; google.api_core FutureWarning filtered in the CLI.)


1.8.9b19 is the feature-complete preview of the 1.8.9 line: everything that
was already in a pull request is in it, and from here 1.8.9 takes fixes only
(tracking #1722). Chat and unattended turns fail closed and `allowed: false`
denies (#1881, #1873); `co auth microsoft` asks once for everything a user can
grant, with OneNote for agents and `co onenote` (#1887); session watches
(#1809); `co search` / `co fetch` (#1725); `co outlook reply --all` (#1834);
a restarted listener keeps `--raw` (#1882); the Wiki keeps a 90-day map and
private mail (#1775), honest Investigation lines (#1814), waits for the
notebook lock (#1885) and reads superseded defaults as today's (#1714); the
paid browser is Chromium 154 with its real screen (#1889); Chinese is typed
once into an empty rich editor (#1877). WhatsApp through the Cloud API waits
until after 2.0. Stable is 1.8.8. See [1.8.9b19 notes](docs/releases/1.8.9b19.md).

- 1.8.9b19 (fail closed with nobody to ask; allowed: false denies, deny beats allow; SKILL.md edits are grants; Microsoft full consent with core fallback and --core; OneNote tool and co onenote; session-owned task and recurring watches; web_search/web_fetch and co search/co fetch; outlook reply --all without self-Cc; listener keeps --raw and logs every exit; wiki init 90-day map and private mail materials; Investigation line names searched sources only; finished investigation waits for the notebook lock; superseded defaults read as current; Chromium 154 and native screen; CJK paste judged by any change; whatsapp-cloud reverted to after 2.0.)

1.8.9b18 is an opt-in preview after 1.8.9b17. The Wiki's person and project
page skills were evolved against `co benchmark` suites, the page validator
stops refusing box-drawing flows and grouped citations, and investigation
evidence travels in the prompt in pieces that fit, with plain-text material
instead of 64-character pieces (#1883, #1884; tracking #1722). Stable is 1.8.8.
See [1.8.9b18 notes](docs/releases/1.8.9b18.md).

- 1.8.9b18 (page skills: read the input then write, write once and stop, Unknown instead of filler, keep mapped handles, last-activity date; validator accepts │▼→ flows and [1, 2]; inline check in bytes; investigation pieces sized to the prompt; final investigate turn inlined when it fits; material.md plain text replaces material-readable.json; examples/wiki-skill-evals.)

1.8.9b17 is an opt-in preview that makes `co/gemini-3.8-flash` the default model
again, by the owner's decision (#1869): 1.8.9b10 through b16 defaulted to the
free `co/llama` (Llama 3.1 8B). The free models stay selectable, and at a zero
balance `co status` names `co/gemma` and `ollama/<model>`. A background
listener now loads the installed package and restarts at most once per
upgrade (#1878), and a Wiki re-map retitles the address-titled pages an
older map made (#1880). Stable remains 1.8.8.
See [1.8.9b17 notes](docs/releases/1.8.9b17.md).

- 1.8.9b17 (Gemini 3.8 default again; free models are the zero-balance tip.)

Earlier in this line:

## Previous preview: 1.8.9b16

1.8.9b16 is an opt-in preview after 1.8.9b15. The Wiki map names people from
the name they write under, a saved contact, or the owner's greeting, and folds
an organisation's subdomains into it; WhatsApp sends pictures and documents, no
longer drops a sender's first group message, and listeners restart into the
installed code after an upgrade (#1870, #1863, #1864, #1866; tracking #1722). Stable is 1.8.8. See [1.8.9b16 notes](docs/releases/1.8.9b16.md).

- 1.8.9b16 (People named by header, saved contact, then the owner's greeting to one recipient; Outlook listing keeps recipient names; organisations are registrable domains and notice-only domains get no page; CLAUDE.md marks a workspace; co whatsapp send/reply --image/--file; group text kind and first-message fixes; listeners record their version and restart after upgrade, listen --restart, send/reply start a listener.)

1.8.9b15 is an opt-in preview after 1.8.9b14. The Wiki reads the Codex weekly
meter and budgets investigation on it, `investigate all --budget N` works one
queue until N points are spent, mapped pages open on what is known, the map
and the nightly update share one lock, and hosted sessions keep the agent's
system prompt (#1843, #1842, #1836, #1855, #1766; tracking #1722).
Stable is 1.8.8. See [1.8.9b15 notes](docs/releases/1.8.9b15.md).

- 1.8.9b15 (Codex weekly meter in status and budgets; investigate all --budget N and --list; manual investigations count toward the weekly budget; reader leads with known facts; build_map holds the maintenance lock; hosted sessions carry the system prompt.)

1.8.9b14 is an opt-in preview after 1.8.9b13. Wiki upkeep works one page per
turn, archives pages an older map made that it would not make now, and a day
holds 30 runner calls so a notebook can catch up (#1840, tracking #1722).
Stable is 1.8.8.

- 1.8.9b14 (Wiki maintenance one page per turn from script-found leads; inline maintain/extract prompts; stale map pages archived to .state/archived/; a spent day serves its slot; runner-owned lines restored; carried-over and page-as-it-stood citations accepted; 30 calls a day, at most 8 for the round's investigation.)

Earlier in this line:


1.8.9b13 is an opt-in preview that adds `co browser import` (#1477): the logins
already in Google Chrome carried into the co browser profile, a login the
target already holds left alone, cookie values never printed. It also returns
`co wiki open` to the local snapshot by default, with the live view behind
`--live` (#1828), and passes benchmark context to the evaluated Agent (#1816).
Stable remains 1.8.8. See [1.8.9b13 notes](docs/releases/1.8.9b13.md).

- 1.8.9b13 (Chrome login import; `co wiki open` local by default.)

Earlier in this line:

## Previous preview: 1.8.9b12

1.8.9b12 is an opt-in preview for subscribed skills and browser task syntax
(#1785, #1786). Subscriptions reconcile withdrawn skills, preserve the
subscriber's own paths, verify and mirror published companion files, and expose
mirrored skills to `co ai`. Natural-language browser tasks use
`co browser "<instruction>"` without the `do` verb. The companion-file relay
change is deployed before this SDK preview is published. Stable remains
1.8.8. The experimental Host watcher introduced in b9 is removed in this
preview; Agent-owned watches are tracked in #1788. See
[1.8.9b12 notes](docs/releases/1.8.9b12.md).

- 1.8.9b12 (subscription reconciliation and signed companion files; browser task syntax without `do`.)

Earlier in this line:

## Previous preview: 1.8.9b11

1.8.9b11 improves the experimental Personal Wiki's first five-day onboarding
pass (#1793): concise, scoped map progress; bounded owner investigation with
explicit partial coverage; and an idempotent map after project investigation.
The isolated end-to-end run and its quality limits are recorded in
[the five-day acceptance report](docs/testing/wiki-onboarding-five-day-2026-09-26.md).
Stable remains 1.8.8. See [1.8.9b11 notes](docs/releases/1.8.9b11.md).

- 1.8.9b11 (five-day Wiki onboarding progress and scope, bounded quick owner pass, project source-window disclosure, and idempotent map reruns.)

Earlier in this line:

1.8.9b10 makes the free, locally hosted `co/llama` the default managed text
model and exposes `co/gemma` as another free choice. Credit errors name the
free route so a session can continue. The default path and tool calling were
exercised against oo-api v0.1.22 in production; audio transcription still uses
Gemini. Stable remains 1.8.8. See [1.8.9b10 notes](docs/releases/1.8.9b10.md).

- 1.8.9b10 (free `co/llama` managed default, `co/gemma` alternative, zero-cost pricing metadata, credit-error free-model tip, preserved Gemini audio transcription; live production completion and tool call verified.)

Earlier in this line:

The b9 preview was published with Host-owned watchers. Their runtime is being
removed in subsequent source builds in favor of session-owned watches (#1788).
The copyable `watch_events` plugin remains available for Agent turns. Stable
remains 1.8.8.

- 1.8.9b9 (published Host file/timer/push watcher preview, subsequently withdrawn from source; copyable Agent iteration plugin retained.)

Earlier in this line:

1.8.9b8 adds `co audit <command>`, which judges whether a CLI, `co` or any
other, is fit for an agent harness from its printed help alone: rules first,
an optional model review last (#1735). Every `co` help page now passes it, after a
full audit and review (#1748). Stable remains 1.8.8. See
[1.8.9b8 notes](docs/releases/1.8.9b8.md).

- 1.8.9b8 (co audit for any CLI: black-box walk of --help pages, rules for prints/hangs/writes/usage/example/self_example/flags/private/params, optional parallel model review, per-rule score; help-gate workflow reviews changed pages; 281 co pages pass every rule; 113 option/argument descriptions and 4 wiki examples added; model review flags 114 → 12.)

Earlier in this line:


1.8.9b7 fixes the first browser turn of a new Claude Station. A SessionStart
ID without a completed native turn is not resumed; the browser starts a new
Claude session and can return it to the terminal. An early native-start failure
rejects the browser request promptly. Stable remains 1.8.8. See
[1.8.9b7 notes](docs/releases/1.8.9b7.md).

- 1.8.9b7 (New Claude Stations can start in the browser; failed native starts reject the matching message.)

Earlier in this line:

1.8.9b6 is an opt-in Wiki maintenance reliability preview. Offline batches
can read their staged local files without interpreting the network restriction
as a ban on local file work. An unchanged batch now needs an explicit,
source-linked no-change receipt before it advances, and numbered Markdown
source labels are normalized before citation validation. Stable remains 1.8.8.
See [1.8.9b6 notes](docs/releases/1.8.9b6.md).

- 1.8.9b6 (Offline Wiki maintenance can use local files; unchanged batches require a receipt; numbered source labels pass citation validation.)

Earlier in this line:

1.8.9b5 is an opt-in Claude Station reliability preview. A browser approval
used to reach OIP while its provider invocation still said `running`, leaving
the owner with no button and Claude waiting indefinitely. The invocation now
enters `awaiting_approval` before the request and returns to `running` after
the answer (#1747). Station also stops advertising selectable native permission
profiles because its browser turns always use Claude's default owner-review
mode. The O Chat label correction remains a separate preview deployment.
Stable is 1.8.8; this beta does not claim Happy Code permission parity.
See [1.8.9b5 notes](docs/releases/1.8.9b5.md).

- 1.8.9b5 (Claude Station approval state follows the blocking Hook; fixed owner review cannot be switched to Auto through the provider profile endpoint.)

Earlier in this line:

1.8.9b3 is the third preview of the 1.8.9 fix line (#1722): six bugs reported
in real use, each a tool that reported success or blamed the wrong party. A
write reports success only once its bytes are on disk (#1338); `co outlook
calendar teams` refuses a personal account before sending linkless invitations
(#1719); a rejected key says whose it is (#1728) and `co create --key` keeps it
(#1341); a plain Agent is told its skills (#1666); `co deploy` no longer sends a
laptop's runtime state over the server's (#1694); `co doctor` survives evals
trimmed mid-walk (#1653). Stable is 1.8.8.

- 1.8.9b3 (write/DiffWriter read back and compare bytes, rejected/timed-out/plan-mode writes are failures, full failure reason in the run log; teams checks allowedOnlineMeetingProviders before creating; O API 401 classified caller vs upstream; co create --key writes under its provider's variable; skills plugin injects the skill list when the skill tool is present; six more rsync excludes for server-owned .co state; doctor skips eval files removed mid-walk.)

Earlier in this line:

1.8.9b2 is the second preview of the 1.8.9 fix line (#1722). Every `co`
command outside `co wiki` now has help an agent can act on (#1721): an
example, what the command changes, and the way back to its parent, enforced
for every page by `tests/unit/test_cli_help_contract.py` (#1657). A
fresh-agent test finds 13 of 13 single-step goals from help alone. Stable is
1.8.8.

- 1.8.9b2 (help contract for 264 commands: examples, what each changes, a generated Back line; CI gate with no exceptions; discovery fixes for co status, co trust, co env set, co skills and co sub; co auth feishu/lark says it creates a Feishu application; co keys --write names ~/.co/ssh/; opt-in fresh-agent discovery test.)

Earlier in this line:


1.8.9 is a fix line: many opt-in previews, each carrying the fixes that have
landed, toward one 1.8.9 stable (tracking: #1722). 1.8.9b1 is its first
preview: an upgraded Wiki notebook's owner page is rebuilt by the map, and a
malformed review suggestion no longer fails an update (#1716). Stable is 1.8.8.

- 1.8.9b1 (fix line opens; upgraded owner page rebuilt from the map when nobody has investigated it; a malformed review proposal is dropped with its reason instead of failing the maintenance batch; Development Status Beta.)

Earlier in this line:


1.8.8 is the stable release of the 1.8.8 line: 1.8.8b12 plus #1686, #1693, #1701
and #1718. The Personal Wiki and the other experimental commands ship
labelled as such; the Wiki's long-term support target remains 1.9.0.

- 1.8.8 (stable: b12; co auth status only reads and unknown words exit 2; one Next line per benchmark refusal; co deploy keeps a symlinked server .venv; Outlook calendar parses Graph's seven-digit times on Python 3.10 and reports local errors in their own words; Development Status Production/Stable.)

Earlier in this line:

1.8.8b12 is an opt-in preview after 1.8.8b11: during `co eval run` the agent
under test can no longer read the benchmark's expected outcomes, and an attempt
that saw them anyway is INVALID, not a pass (#1712); plus browser, Wiki and docs
promises found unkept by the last walk through b11. Stable remains 1.8.7.

- 1.8.8b12 (eval-run tool guard for .co/benchmarks and eval-runs, INVALID attempts; tab ls/list/close start no daemon; client deadlines = daemon deadline + 10s and reads give up on a frozen daemon; forced close removes its files; paid engine profile under CO_BROWSER_PROFILE_DIR/onion; benchmark list prose to stderr; co create . suggests a name; co wiki show me; per-root launchd labels with migration; host.md and connect.md corrected.)

Earlier in this line:

1.8.8b11 is 1.8.8b10 as built: b10 was tagged but its wheel could not be built
from the source package (co ai prompt links to design records no longer
shipped), so it never reached PyPI. The links are gone and a test checks
every link in the package.

- 1.8.8b11 (1.8.8b10's changes; 18 dangling co_ai prompt symlinks removed; a unit test that every symlink inside connectonion/ resolves to a shipped file.)

1.8.8b10 (never published) is an opt-in preview after 1.8.8b9: what a second walk through the
same five areas found on b9 as published. Every `co browser` command ends
within its deadline and `close` is never refused (#1709, #1704); a device that
joins right after the host starts sees the next turn, and a host restart gives
`TurnLostError` (#1708); a first benchmark no longer spends a dollar and
refusals exit non-zero (#1707); `co wiki start` asks again when what it showed
changed, and `co claude run` stops the child it started (#1706). Stable
remains 1.8.7.

- 1.8.8b10 (per-command daemon deadlines with cancellation, reserved slots for status/close/tab, client-side connect and read deadlines, read commands no longer start a daemon; viewer joins before the Home snapshot, relay "agent not connected" during resume becomes TurnLostError, slow on_approval declined at the deadline, co trust validates addresses; benchmark example self-contained, co eval run --max-iterations (10) and a spend notice, co create/co deploy refusals exit 1 and co create refuses an existing folder before any setup, internal docs out of the wheel; consent fingerprint re-asks on any change, co claude run stops its child on SIGTERM, co wiki init --name makes the owner page.)

Earlier in this line:

1.8.8b9 is an opt-in preview after 1.8.8b8. It gives the scheduler a command
and a manual: `co schedule` lists, checks, runs, pauses and resumes the
entries in `.co/schedule.yaml` (#1685), and `docs/cli/schedule.md` documents
the file for the first time (#1680). One slow or hung entry no longer stops
the others (#1681), and a schedule written into a running agent starts
without a restart (#1682). Stable remains 1.8.7.

- 1.8.8b9 (co schedule list/check/run/pause/resume writing only schedule-state.json; each due entry claimed as running and run as its own task; the clock always starts; deploy no longer sends a local schedule-state.json; Wiki runs confined, no full-access Codex or bypassPermissions while reading mail (#1691); headless Claude Code back in safe mode and Station browser turns ask the owner (#1687); one browser daemon per user however they logged in (#1684); experimental labels in every help surface (#1688); first-run messages that are true, host() reads the project .env (#1697); the Wiki loses no mail past 200 a week and never pays twice for a written batch (#1690); dependency caps and install lines without --pre, internal docs out of the wheel (#1696); connect().input() honours its timeout and surfaces approvals (#1700); the inbox behaves like its docs (#1698).)

Earlier in this line:

1.8.8b8 is an opt-in preview after 1.8.8b7. `co wiki` gets the command
surface agreed as its help pages (#1656): fourteen commands in four groups,
each printing its page word for word, with a test holding every page to the
code. `investigate` takes a category or `me`, `sync` is the whole update, and
a run of every command on a real notebook fixed upkeep that could stop for
good (#1670). Stable remains 1.8.7; the Wiki becomes long-term supported in
1.9.0, after it is named (#1664).

- 1.8.8b8 (co wiki: the agreed surface and verbatim help pages; investigate people|projects|orgs|skills --limit/--list and investigate me; sync runs maintenance then one page and is what the schedule runs; sources add/remove, config set route.<stage>, logs --usage; old names still work until 1.9; investigations appear in logs with their cost; one refused page no longer holds back a maintenance batch; the daily round tries the next page when the busiest does not fit the day's calls; projects read their sessions, not mail that names them.)

Earlier in this line:


1.8.8b7 is an opt-in preview after 1.8.8b6. It adds skill benchmarks — write at
least five cases before the skill, score the real Agent on them, edit only the
skill and rerun (#1642) — and `co browser network` / `co browser cookies`,
including HAR recording, on the tab names `-t` already has (#1597). It also
brings finished work onto main: `co discord` and the `co telegram` inbox verbs
(#1674, #1671), `co tiktok` post plans (#1675) and Gemini image output
(#1672), all marked experimental in `co --help` (#1676), and stops Outlook
resending mail after a 504 (#1669). Stable
remains 1.8.7; the Personal Wiki acceptance target remains 1.9.0.

- 1.8.8b7 (co benchmark list/check and co eval run/report: a frozen standard, per-expectation PASS/FAIL/UNVERIFIED with evidence, a skill that did not run fails the case, immutable reports compared run to run; the older co eval is unchanged. co browser -t TAB network requests/request/har start/har stop and cookies ls/set/clear/save/load, values shaped unless --raw, files 0600. Agent(tools=[skill]) can be constructed again. co discord and co telegram listen/receive/reply as inbox providers; co tiktok post plans and inspect; LLMResponse.images, agent.last_images and generate_image for Gemini image models; Outlook no longer retries sends on 503/504; wiki, claude, discord and tiktok marked Experimental in co --help.)

Earlier in this line:

1.8.8b6 is an opt-in preview after 1.8.8b5. The map now fills the owner's own
Wiki page (#1655), and two correspondent rules no longer drop or invent people.
Stable remains 1.8.7; the Personal Wiki acceptance target remains 1.9.0.

- 1.8.8b6 (The owner's page is titled and filled by the map, with top correspondents, projects and possible own addresses; notification addresses the owner once replied to are notices; consumer mail.com addresses are people again.)

Earlier in this line:


1.8.8b5 is an opt-in preview after 1.8.8b4 (the Claude Code beta, released
separately). It carries one conversation on two devices (#1606) and the CLI
sweep of #1493, #1292, #1496, #1457, #1339, #1475, #1605, #1387, #1375, #1633
and #1617. Stable remains 1.8.7.

- 1.8.8b5 (One conversation open on several devices of the same identity, through the relay too; a device switch no longer erases a turn; co browser close ends what it owned; refused commands logged in full; co proxy diagnose names endpoints; co whatsapp react and group create/add.)

Earlier in this line:

The Personal Wiki feature targets 1.9.0 (#1443). Stable 1.8.7 shipped the
dashboard patch. This 1.8.8b4 candidate remains an opt-in preview; published
1.8.8b1 and earlier 1.8.7b1–b4 previews remain immutable historical artifacts.
There was no published 1.8.8b2. The preview does not automatically accept the
full 1.9.0 Wiki release.

- 1.8.8b4 (Native Claude Code terminal sharing through OIP Station, signed browser pairing and control transfer, direct same-session continuation, and scoped approval for browser-initiated workspace edits.)
- 1.8.8b3 (Preview the repaired real-person investigation flow, owner-alias hints, source-state explanations, private full-page opening, and a stable Wiki workspace for scheduled runs. The 1.9.0 quality and harness acceptance gates remain open; b2 was not published.)
- 1.8.8b1 (Retarget the validated Wiki preview to its dedicated 1.8.8 feature line; preserve dry-run semantics when combined with backfill or scheduled execution.)
- 1.8.7b4 (Readable Wiki CLI output, help as the workflow guide, real-page discovery, organization maps and Skill source snapshots; validated investigation and staged maintenance preserve canonical pages.)
- 1.8.7b3 (Noninteractive Wiki initialization with connected mailbox discovery and deferred authentication tips)
- 1.8.7b2 (Wiki memory workflow preview: attributed reflections, explicit inquiry model stages, durable local capture, reviewable connections and bounded daily investigation; design acceptance remains tracked separately)
- 1.8.7b1 (Wiki beta preview: partial source failures, refreshed map metadata, consistent skill search, remote identity normalization, automated correspondent labels and accurate reader/doctor states; offline and Chrome acceptance passed)

- 1.8.7a3 (Wiki initialization preview: explicit People metadata selection, grouped skill installations, temporary project exclusion; local acceptance recorded in PR #1613)

### Version History
- 1.8.7: Control Center accepts 128 MiB HTML snapshots with a 256 MiB transport envelope. Oversized/unreadable pages show a visible error; failed sends can retry. Stable patch from 1.8.6; Personal Wiki now targets 1.9.0 (#1443).
- 1.8.6 (**stable: WhatsApp as an inbox, with an undo.** A linked device sees
  the groups the number is in and answers only where it was addressed; `edit`
  and `delete` make a wrong answer in front of a customer recoverable; text is
  read as Markdown and arrives as formatting. Local models do text, structured
  output and tools, and fail loudly rather than falling back. Accepted against
  a real account on 19 September, which was #1555's gate.)
- 1.8.6a9 (**alpha: nothing is not a message.** `co whatsapp send <chat>` with
  no text read stdin, reached EOF and delivered an empty bubble — an id
  printed, exit 0, and a row in `sent.jsonl` saying it worked, so every habit
  that catches a bad send reported success, because it *was* a successful send
  of nothing. Two of them reached real groups that way, one a customer's, where
  the only remaining move is to delete a message somebody has already read.
  Empty and whitespace-only text is now a usage error on `send`, `reply` and
  `edit`: nothing is sent, nothing is logged, and a refused `reply` neither
  marks the question answered nor puts the answering reaction on it.)
- 1.8.6a8 (**alpha: you can take back what the bot said, and it stops looking
  machine-generated.** `edit` replaces the text of a message this account sent
  and `delete` removes one for everyone, both from the id `send` already
  prints — until now the only repair for a wrong answer in a group was a second
  message leaving the wrong one above it. Text is read as Markdown and
  translated into WhatsApp's own marks, because the thing writing it is a model
  and `**ready**` was arriving with the asterisks still on. Two defects found
  by using a7 after publishing it: `check` printed its next step twice, and
  exited 0 while reporting that nothing was arriving. A third found while
  verifying on the real account: `sent.jsonl` held the Markdown that was typed
  rather than the text that was sent, so `log` showed a message nobody in the
  chat had seen.)
- 1.8.6a7 (**alpha: the diagnostic stops claiming the network.** `check` printed
  "reachable" from four facts that are not the network — a package being
  importable, a row in SQLite, a timestamp in a shared library, a pid in a lock
  file — so a listener whose socket had quietly stopped still got a green tick,
  which is this release's own failure sitting inside the command people run to
  find it. The listener now records its connection on every transition and
  `check` says two separate things: configured, and connected as whom since
  when. When the record belongs to a process that is no longer the listener it
  says it cannot tell, which was not previously expressible.)
- 1.8.6a6 (**alpha: things that happen to the account stop being silence.** A
  message that arrives and cannot be decrypted is recorded instead of
  discarded — the sender saw it delivered, and until now nothing anywhere said
  it had existed. Being added to a group is a record addressed to the bot, an
  edit says it is an edit, and a rename joins the record without waking
  anybody: recording and waking are different questions, and only what is about
  the bot interrupts. No new fields — the record stays at ten after three
  releases of shape changes. Also takes anyio 4.15.1, where two advisories
  against 4.12.0 are fixed.)
- 1.8.6a5 (**alpha: you can find a conversation and read it back.** `chats`
  lists what the inbox has seen — id, group or direct, how many messages, how
  many were for the bot, who spoke last — so the chat id that `send` and `reply`
  both need finally comes from a command rather than from grepping a log. `log`
  takes `--chat`, `--sender`, `--since` and `-n`, and keeps the messages that
  never named the bot, because `mention_only` decides when it speaks and not
  what it may read back. The gap between a conversation's two counts is the
  context there is to ask for.)
- 1.8.6a4 (**alpha: the bot knows who is talking, what they mean, and when it
  has stopped listening.** A sender arrives with a name instead of an opaque
  `…@lid`, read from contacts already on disk. `--context N` hands a consumer
  the turns before a message, our own replies included — `mention_only` had been
  deciding *what the bot may know* under a name about *when it speaks*. And a
  listener whose phone unlinked it, whose session another client took, or whose
  number was banned now stops with a reason and exit 3 instead of holding a
  socket that will never deliver again: we were handling three of neonize's 37
  events, and "nobody has messaged us" was indistinguishable from "we were
  logged out yesterday".)
- 1.8.6a3 (**alpha: a message says what it is and what it answers.** A reply
  carries `quoted` — the id, sender, text and kind of the message it answers,
  and `from_me`, which separates a reply to the bot from two colleagues talking.
  All of it had been arriving in every reply since the first version of this
  provider and was being dropped one field after `mentionedJID`. A message
  carries `kind`, so a photo, a sticker and a message with nothing in it stop
  being the same input; captions ride along in `text`, and a variant we have
  never seen keeps the platform's own name rather than arriving as nothing.
  `co gmail inbox --since 30d --json` composes at last — the window narrows the
  query the envelope already pages through, so the cursor, the cap and
  `complete` keep the meanings they had. The calendar's full journey is verified
  against a real account with every notification confirmed in a real mailbox.)
- 1.8.6a2 (**alpha: the bot answers where it was asked, and says so while it
  works.** A WhatsApp @mention registers whichever id the group addresses the
  account by, so a number WhatsApp has migrated to LID addressing is reachable
  at all; a reply quotes the message it answers instead of arriving as a loose
  line; and a message the bot will answer is marked as it is queued and re-marked
  when the answer is on its way, so the minutes in between stop looking like a
  bot that has crashed. Every message is readable on protobuf 7, `check` calls a
  device linked only once a phone has confirmed it, and the extra names the
  system library pip cannot supply. A mail date window keeps its *recent* end and
  says when it had to cut. A listing number now carries which listing it came
  from, so `co outlook cancel` can no longer resolve an inbox row and delete
  correspondence nobody named. Errors go to stderr, and an unreachable local
  model is diagnosed as a local model rather than as the user's internet.)
- 1.8.6a1 (**alpha: a model on your own machine.** `model="ollama/…"` needs no
  key, no credits and no request leaving the laptop; any other local runtime —
  LM Studio, vLLM, an internal gateway — is reached with an explicit `base_url`,
  which is checked *before* name inference so a locally named `gpt-4` cannot
  capture your cloud key. Existing routing is untouched, unknown names still
  error rather than falling back locally. WhatsApp joins Feishu and Lark as an
  inbox provider behind an optional extra, as a linked companion device because
  the Cloud API cannot join a group a human made. Mail takes `--since`/`--until`,
  Outlook gains `--json`, and Gmail refuses the one combination not yet composed
  rather than dropping the window. `done.jsonl` names the consumer, closing a
  1.8.5 known limit. Stable remains 1.8.5; WhatsApp is **not** accepted against a
  real account.)
- 1.8.5 (**stable: a chat bot is a directory of files.** `co feishu` / `co lark`
  turn a bot into `~/.co/inbox/<provider>/` — nine verbs, an atomic take so two
  consumers never get one message, and a message sent while the listener was
  down read back on reconnect and queued exactly once. That last property was
  the gate, open since 8 September and closed on a live tenant on the 15th; what
  had blocked it was a bot permission neither setup route granted, not the
  recovery code. The CLI's next-step contract is audited rather than asserted:
  one next step per refusal, a typo ending at a runnable command, `co commands`
  listing all 199. `co gcalendar` invitations reach their attendees. Secrets can
  be encrypted under a key derived from the agent's own key with no keychain to
  be unreachable. Promotes eleven previews; 9,491 offline tests pass. Known
  limits: no sender allowlist until 1.9, and #1503, #1513, #1525.)
- 1.8.5b11 (**beta: the CLI names a next command, and invitations arrive.**
  `co gcalendar` never passed Google's `sendUpdates`, so an event with attendees
  notified nobody — and the confirmation read identically whether three people
  were invited or none, so the silent failure looked like success until a
  client's guest mentioned it. Update and delete were worse: an attendee was
  never told a meeting moved. A time entered as `16:30+10:00` also confirmed as
  `06:30 AM` with no zone, and is now echoed in the zone it was written in. The
  `cli-skill-design` audit found every deliberate
  refusal printing two next steps, typos ending at `--help` even when the answer
  was known, two failures naming no command, and the `co env` skill missing
  everything b9 shipped. A missing bot scope now prints a link that grants it.
  #1462's reconnect gate passed, recovery having never been permitted to run
  before. Stable remains 1.8.4.)
- 1.8.5b10 (**beta: `co auth lark` creates an application and returns its
  secret** — correcting b9, which shipped a warning saying it could not. The
  cause was one path segment: we printed the SDK's
  `<open-host>/page/launcher?user_code=…`, and that page renders "Link expired"
  when its own ack call fails, for a code the server reports as pending in the
  same second. `lark-cli` never uses that URL; it builds
  `<open-host>/page/cli?user_code=…`. Pointed there, the same tenant produced the
  creation form, an application and a 32-character secret, verified end to end
  through the real command and `co lark check`. b8's accounts-domain override is
  removed — brand selects the verification host, not where the protocol begins.
  `--app-id` reuse works; b9 claimed otherwise from a launcher-only test. Stable
  remains 1.8.4.)
- 1.8.5b9 (**beta: an app secret can be encrypted.** `co env set --secret`
  writes ciphertext under a key derived at a SLIP-0013 path and stored nowhere,
  and `co env rotate` moves it to the next index — no master key, so no keychain
  to be unreachable on a machine with no logged-in human. The root is
  `.co/keys/agent.key`, not the optional `recovery.txt`: writing the twelve
  words down and deleting that file is correct, and must not orphan a secret.
  Those words still reach it, because the agent key is derived from them.
  Alongside it, `co env set --from-console` accepts the one app credential a
  person can legitimately type, and `co auth lark` reports the server's real
  link lifetime — it had been quoting the SDK's fallback. It also shipped a
  warning about a "Link expired" page on data-residency tenants; **that named
  the wrong cause and is corrected in b10** (#1537). Stable remains 1.8.4.)
- 1.8.5b8 (**beta: `co auth lark` begins on Lark.** It printed a Feishu link
  and told Lark users to run `co auth feishu`; `brand` decided the env prefix
  and nothing else. Now the accounts domain, every sentence, and the reuse
  command offered from lark-cli's config follow the brand — the last from the
  application's recorded brand, not the word typed. Stable remains 1.8.4.)
- 1.8.5b7 (**beta: the tab the site opened is reachable.** A page arriving
  without a session appeared on no board, so every `-t` command kept running in
  the page before it. `list_pages` and `switch_page` fix that, and `tab ls`
  names them when a page is unclaimed. A page another session drives is still
  refused by name. Server side, the preview catalogue stopped advertising an
  Intel build whose bytes were never uploaded — its digest disagreed with the
  object at that key, so preview callers saw a checksum mismatch. Stable
  remains 1.8.4.)
- 1.8.5b6 (**beta: the driver comes from PyPI.** `onionwright` held only a name
  reservation there while the real client travelled a licence-gated endpoint;
  it is published normally now, so the installer is 289 lines shorter and
  `pip install 'connectonion[wtf]'` works. The version is a floor, not a pin —
  oo-api enforces `minimum_client_version` per artifact. The browser binary is
  still licence-gated. Stable remains 1.8.4.)
- 1.8.5b5 (**beta: asking for the paid engine gets you the paid engine.** The
  route to the WTF Browser was three commands and you learned the second by
  failing; the first asked the caller to decide nothing, because the engine
  cannot run without its client. An explicit `--engine wtf` now fetches it,
  while `auto`, `system` and even `--engine wtf help` still install nothing.
  The paid browser also runs on Intel Macs now: the object had been staged and
  unpromoted since a gate failure on 2026-09-04, and its re-run passed on real
  Intel hardware. Stable remains 1.8.4.)
- 1.8.5b4 (**beta: pip declined, and we reported an exit code.**
  `co browser install-onion` ended on `pip could not install Onionwright
  (exit 1)` where pip had refused by PEP 668 policy and named the override
  itself — the ordinary case on Homebrew and distro Pythons, and the documented
  route to the paid engine. pip's output is captured and printed back; a policy
  refusal names the interpreter and both ways past it. `--break-system-packages`
  is opt-in and never re-offered after it was used. Stable remains 1.8.4.)
- 1.8.5b3 (**beta: two ways a browser could waste an afternoon.** `wait` takes
  seconds while everything around it is named in milliseconds, so `wait 2500`
  held a tab for 41 minutes and every command behind it timed out while
  `status` kept answering — capped at 60s and refused before the lock, naming
  the value you meant. And an engine-pinned daemon refused every bare command
  including the `close` its own error told you to run: `auto` is no preference
  now, page-less verbs are never gated, and a refusal names only commands that
  daemon would accept. A dead paid session names its recovery, and the paid
  engine says it bills before it spends. Stable remains 1.8.4.)
- 1.8.5b2 (**beta: the settings b1 made you repeat.** `co browser config`
  gives the browser engine a default so `--engine` becomes an override; the
  paid engine is `wtf`, not `onion`; `co <provider> serve` is `consume`;
  `co auth feishu --app-id` reuses a bot already in your groups. Every exit
  on the inbox surface names a command, and a co-inbox skill ships with a
  two-way parity test. Stable remains 1.8.4.)
- 1.8.5b1 (**beta: the Feishu and Lark inbox, and the consumers that answer
  from it.** `co auth feishu` creates the application by QR instead of
  eleven console steps; `co <provider> listen` writes every message into
  `~/.co/inbox/<provider>/` and acknowledges within the platform's
  three-second window; `co ai --listen` and a Host lifespan answer from that
  directory, one session per conversation, recorded with `via` and the
  sender. Carries the permission work from 1.8.5a1 and 1.8.5a2. Stable
  remains 1.8.4: the reconnect-gap gate in #1462 has not passed.)
- 1.8.5a2 (**opt-in preview: a command runs unless a rule holds it back.**
  `1.8.5a1` answered #1481 with a longer allowlist; this replaces the list.
  Everything it refused is still refused, and three rules the list had been
  enforcing by omission are written down: a command whose argument is a
  program asks, a command that sends something to somebody asks, and a
  command that writes through its arguments gets the workspace check. Also
  fixes #1488, a grant defeated by the filter it was piped through, and
  #1447, 438 refused TodoList calls in six days. Stable remains 1.8.4;
  the Feishu inbox is not in this preview.)
- 1.8.5a1 (**opt-in preview: an unattended agent can read its own output.** In
  Auto only eleven test/build commands auto-approved, so everything else asked
  — and with nobody to ask, asking is refusing. A scheduled run died on
  `co browser … get_text | head -40`: the granted browser command, refused for
  the filter on its output, 28 iterations into 300, no comments posted, no
  report written (#1481). Read-only commands now run, alone or as segments
  beside a granted command, while every other segment still needs its own
  grant. `sed` and `awk` are deliberately not on that list: they take a
  program, and `awk 'BEGIN{system(...)}'` reads like an inspection. A shell
  redirect is held to the write tool's rule — inside the workspace it is a
  reversible edit, a control file or an outside path is denied — and a heredoc
  is classified by its first line, so `cat << EOF > src/main.rs` works and
  `bash << EOF` still asks. Key material is refused by path component,
  filename and suffix wherever it sits, by shell and by tool, because the
  workspace boundary does not protect a committed key or the agent's own
  `.co/keys/`. An explicit grant — `host.yaml`, a skill's `tools:`, a human's
  session approval — now runs the call for any effect class instead of being
  discarded, and `co`'s strong verbs classify by verb so a wildcard over `co`
  cannot reach them. A refusal carries the exact grant that would allow the
  call, in `.co/host.yaml` or a skill's `tools:`, so an agent that gets
  refused says what to add instead of going quiet. Three defects in 1.8.4 came out of exercising it: a `quiet=True`
  agent crashed on every auto-approved call, the policy decision never reached
  the run trace, and `read_file` allowed what `cat` refused. Carries the second
  wave of test-suite work (#1474) and the Control Center layout fix (#1482).
  Stable stays 1.8.4; this is not Latest and needs `--pre` or an exact pin.)
- 1.8.4 (**stable — explicit configuration and reviewed operations:** `co env`
  safely inspects and edits settings; Gmail preserves reviewed content and recovers
  uncertain sends; Synology verifies sharing settings and supports durable file
  operations; Outlook names credential failures and exposes previewed calendar
  writes. Background task shutdown reaps its process tree and output reader.)
- 1.8.4a2 (**preview recovery fix:** Gmail-preserved attempt markers recover a
  lost send receipt despite rewritten Message-ID; bounded unique lookup remains
  fail-closed. Full real Gmail/Drive acceptance passed; physical NAS pending.)
- 1.8.4a1 (**opt-in preview of 1.8.4:** owner-authorized preview publication before
  the final live Gmail/Drive and physical NAS journeys. Runtime/platform checks,
  local hosting, browser and installed-artifact checks pass. Stable stays 1.8.3;
  the preview is not Latest and requires an explicit version pin or --pre.)
- 1.8.3 (**Google tools with local credentials, published 6 September 2026:**
  unify Gmail, Drive, Calendar and YouTube authorization and command discovery;
  add Gmail draft attachments, Calendar CLI and preview-confirmed YouTube
  uploads/metadata updates. Preserve local token ownership, refresh rotation
  and granted scopes. Include output-only discoverability tests, safe error
  messages and upgrade instructions. No TikTok or new messaging adapters.)
- 1.8.2 (**Gemini 3.8 Flash:** add Gemini 3.8 Flash to the managed and
  direct-provider paths and make it the product-wide default. Remove deprecated
  3.8 sampling fields, validate reasoning levels, keep the synchronous Agent
  response boundary explicit, and retain Gemini 3.7 plus OpenAI/Anthropic as
  deliberate selections. Backend and client regression suites gate the change.)

**1.8.1 final acceptance:** the free system browser remains the default; only
explicit `--engine onion` selects paid operation. Linux CLI free → close → Onion
→ normal actions → close → free passed against the exercised candidate, costing
one $0.025 interval on a dedicated test account. The final release also includes
#1425 (status probes no longer falsely report installed Chromium missing) and
#1430 (proxy rejection and Chrome network-error documents produce typed nonzero
navigation failures). Correct proxy credentials still navigate successfully.
There is no paid UI-panel requirement: engine selection is a CLI/session-level
operation, not per-read/write switching. macOS paid production artifacts remain
unavailable; system Chrome is supported and Apple signing is not this release's
gate. No new paid session is required for final non-billing regression checks.
- 1.8.1a1 (**the preview that exercises 1.8.1 before it is called stable, and the release where paying for a browser became something you ask for.** Everything listed under 1.8.1 below is here; what is new to this line is the browser. `co browser go_to example.com` could open a paid Onion session and charge $0.025 per fifteen minutes on any machine that happened to have Onionwright installed and credit in the account, because `auto` — which is also the value a command sends when it names no engine at all — resolved to the paid engine whenever its preflight succeeded (#1327). It now resolves to the installed system Chrome without importing Onionwright, reading paid credentials or calling oo-api; `--engine onion` is the only way to spend money, and it still fails with a typed error rather than falling back. Fixing the CLI option alone would not have done it: an Agent gets its engine from the browser core's own default, so what changed is where `auto` resolves rather than what the flag says. The paid target moves to Chromium 151.0.7922.222 with Onionwright 0.0.14, whose Linux x86_64 and arm64 artifacts are live in the production catalogue and whose bytes were hashed from the bucket rather than read off the pull request that listed them. macOS has no production .222 object yet, so an explicit `--engine onion` on a Mac returns the typed unavailable error until openonion/browser#127 lands. This is an opt-in preview for exercise, not Stable or Latest; 1.8.1 is cut once it has been run.)
- 1.8.1 (**a relayed session is now opaque to the relay, and a host keeps no file it can be taken down by.** The `SEAL` handshake 1.8.0 gave direct sockets is offered on the relay socket too; the oo-api proxy reads only `to` from the first frame and forwards the rest verbatim, so no relay change was needed and every frame of a relayed session — CONNECT, INPUT, EXEC, outputs, files — is ciphertext to the relay. Inside a seal the CONNECT and any ONBOARD_SUBMIT must be signed by the identity that sealed the socket, which is what makes the one-use signature ledger unnecessary there: it is not consulted. A `co host` process runs one worker and keeps the ledger it still needs for older clients in memory; `.co/replay.sqlite3` is written only by `create_app()` deployments that fork workers, and it now recreates its own schema if the file is removed under a running host. Why now: on 2026-09-03 a deploy's `rsync --delete` removed that file on the Melbourne rental host, the deploy helper died before restarting the service, and every signed request was refused for 2h44m — 217 refusals, all `misconfigured: replay protection unavailable` — until a manual restart (#1402, #1403). A 1.8.0 host behind the relay still works with a 1.8.1 client: the client's SEAL comes back as an unknown type and it opens a fresh bare relay socket, TLS to the relay as before.)
- 1.8.0 (**stable: a browser on a server leaves the internet from your own computer, and a self-hosted agent needs one open port to be reached directly.** Since b1 the direct OIP socket is sealed end to end: `SEAL`/`SEALED_OK` exchange one-time X25519 keys signed by both Ed25519 identities (the address already is the key), and every frame after travels in a NaCl Box with a per-direction counter. A captured frame is unreadable and a replayed one does not open, so the "public endpoints must be https" rule is gone — no domain, certificate or Caddy on the host; the relay keeps forwarding control frames only. Exercised on a second, independently provisioned pair the same day: a Parrot OS laptop in Sydney lending its connection to the internal Melbourne rental host (GCP e2-small, hand-provisioned under 1.6, announcing `http://34.129.161.131:8001`); `api.ipify.org` and `ifconfig.me` saw `129.94.43.159`, `co proxy stop` broke the tab with `ERR_TUNNEL_CONNECTION_FAILED`, and the host's own agent and Lark gateway stayed up through it. Found and fixed on that run: the sealed socket lacked `async for`. Found and recorded: a 2 GB host cannot carry a leftover crawl browser and the paid engine at once. Everything listed under 1.8.0b1 ships unchanged.)
- 1.8.0b1 (**the first 1.8 beta: the Remote Browser lends your computer's connection across the internet, and the paid engine can pay.** `co proxy share` now dials out from your computer to the host, so it works from behind any home or office NAT — nothing listens on your side, and the host pushes resolve/connect/data down one authenticated WebSocket. `co remote-browser config` remembers the host once, headed is the default, and the `remote-browser` session state survives host restarts. Onionwright 0.0.13 is required and installed: it is the first client that signs the spend authorization production has demanded since the server-side change, and a final version defaults to the production channel. Measured 2026-09-02 across two machines — a Google Cloud server (`35.229.135.74`) and a laptop behind a home NAT in Sydney: `api.ipify.org` and `ifconfig.me` both saw the laptop's `129.94.43.159`; `co proxy stop` broke the tab with `ERR_TUNNEL_CONNECTION_FAILED` instead of falling back; the session cost exactly one interval, $0.025. Also carried: global-credential `co init` by default, dotenv loaded from the canonical project root, secure SMS pairing, the canonical `oo` skill, OIP relay-session fixes. Beta means the 1.8 feature set is frozen for exercise; `1.8.0` is cut once this path has been run by more than its authors.)
- 1.8.0a5 (**a phone joins an Agent's SMS inbox without ever receiving the Agent private key.** `co sms pair` creates a short-lived Ed25519-signed QR challenge; Android verifies it, creates a non-exportable P-256 Keystore identity, and signs its claim. The owner compares a six-digit short authentication string before the Agent signs activation for that exact device key. The resulting phone credential is upload-only and independently revocable, pending pairing survives Android restarts, and the server stores hashes, public keys, signatures, and ciphertext rather than either endpoint's private key. The Python APIs and CLI cover pairing, inbox reads, acknowledgement, deletion, device inventory, and revocation; v1 remains readable during rollout. Shared Python/Kotlin vectors and a hosted Android → oo-api → PostgreSQL → Agent lifecycle prove signed pairing, decryption, and synchronized deletion. The six digits are a human comparison aid, not a standalone authenticator, and the protocol has not received an independent cryptographic audit.)
- 1.8.0a4 (**an AI agent can receive SMS without giving the server the message.** `create_sms_pairing()` binds an Android default-SMS endpoint to one Agent address; `get_sms()` and `wait_for_sms()` fetch ciphertext from oo-api and decrypt it only inside that Agent project. The tools support acknowledgement, deletion, device listing and revocation, validate every path identifier, and always mark SMS as untrusted input. The frozen cross-language vector proves Kotlin/Python sealed-box compatibility; tampered ciphertext fails closed.)
- 1.8.0a3 (**a browser on a server can now reach the internet through your own computer.** `co proxy share to <address>` lends this machine's connection to one authorized agent, and `co remote-browser <address> start --proxy shared` sends that session's egress through it — so pages see your address instead of the data centre's. Measured across two machines: a Google Cloud server running the paid Chromium 151 reported `129.94.43.159`, the sharing laptop's address, rather than its own `34.21.243.229`. Sharing a connection is not sharing the network behind it: the share applies the same destination policy as the host's own gateway, so the sharer's router, localhost and LAN answer `403 DESTINATION_ADDRESS_DENIED`. The host still resolves and pins one numeric address itself and asks the share for that exact address, never the hostname.

  This rests on the fail-closed egress boundary that lands in the same release: a frozen destination policy, an authenticated loopback gateway that owns DNS and dials only approved numeric sockets, a Host-private browser runtime separate from local `co browser`, and a native preflight that makes the browser prove it used the gateway before any page is opened. Each level was reviewed adversarially before merge; six real defects were found and fixed, including a WebRTC switch Chrome does not define that left non-proxied UDP fully open, and a preflight that could never pass while every test was green.

  the first end-to-end Linux paid Onion Browser preview.** Engine selection is resolved once as `auto`, `system`, or strict `onion` before a session can charge; system mode remains credential-free and non-billable, while paid preparation verifies the exact signed platform manifest, artifact checksum, compatibility, and executable before the $0.025 interval boundary. `co browser install-onion` now bootstraps the private Onionwright 0.0.12 wheel through an authenticated, pinned-Ed25519, checksum-verified production path without starting a daemon or paid session. The Linux Chromium 151 customer path has passed production download, launch, HTTPS, WebGL, browser-download, renewal, close/release, and native proxy-auth acceptance. Remote Browser pins the private engine and proves server-owned egress before seed cookies or a user page. macOS remains an explicitly internal ad-hoc enterprise build; Developer ID signing, notarization, and public paid-catalogue promotion are later gates.)
- 1.8.0a2 (**the async browser core goes concurrent**: the browser daemon runs sessions concurrently instead of one serial loop — one long `do` no longer starves every other session; the synchronous BrowserAutomation API is preserved unchanged over the async core, so existing scripts and skills keep working verbatim (#500); the Remote Browser gains an owner-bound lifecycle over OIP (#1298 content, start/status/stop settled deterministically); and the full async driver parity audit closes the last four public verbs (#1288). Cut from the exercised #1317 consolidation, hosted matrices green on Python 3.10–3.13, macOS and Windows.)
- 1.8.0a1 (**the first 1.8 preview**: cut from `main` once 1.7 was feature-frozen (see the 1.7.0b1 entry) — new feature work resumes here rather than on the stabilising 1.7 line. `co server new --region` lets an operator pick a region and route around a single region's server-address quota instead of having nowhere to go once it fills (#713); `co email share`/`unshare` let one account grant another send access to one of its addresses without transferring ownership or sharing a private key (#1137), with `resolve_email_owner` also fixed to recognise addresses added after the original multi-address work shipped; and the signed proxy-grant primitives (`connectonion.network.proxy`) that a future `co proxy` will use land as a library module with no CLI surface yet.)
- 1.7.4 (**a deploy that deletes the replay ledger no longer takes a 1.7 host down with it.** A 1.7 host keeps one-use signature digests in `.co/replay.sqlite3` and created that schema once, at startup, so any deploy that replaced or removed the file left an empty database behind: every later signed call raised `no such table: used_signatures` and the host refused all authenticated work while still reporting itself healthy. That is what took the Melbourne rental host offline for 2h44m on 2026-09-03. The store now tells a vanished ledger from a real fault — only a missing table is rebuilt, once, with the claim retried once and a warning naming the file, the likely cause and the consequence, while corruption, `database is locked` and I/O errors keep failing closed. 1.8 fixes the same outage differently, by giving a single-process host an in-memory ledger, which needs the sealed channel 1.7 does not have. Backport #1420 of #1403; ledger #1407.)
- 1.7.3 (**global credentials by default, and one project keeps one environment.** Plain `co init` no longer writes project files: it creates or reuses the global identity and `~/.co/keys.env`, and project setup is `co init ./` or an explicit directory. Existing global provider keys are preserved; only an explicit `--key` is saved globally. Offline setup keeps the signing identity and recovers a missing `keys.env` without rotating the keypair. Project `.env` resolves from the same bounded project root as identity and auth, even from a subdirectory: explicit process variables win, then project `.env`, then global `~/.co/keys.env`. Carries the canonical `oo` useful skill, the corrected subscription hint, and the pypdf lockfile security update. No browser product changes. The same fixes are in main from 1.8.0b1. The earlier 1.7.2 candidate was cancelled before publication; its tag was not moved.)
- 1.7.2 (**one project keeps one environment, even from a subdirectory.** Package startup and Gmail, Outlook, GDrive, and Synology CLI reloads now resolve the same bounded project root as identity, auth, and status. Explicit process variables still win, project `.env` comes next, and global `~/.co/keys.env` remains a fallback; an unrelated nested `.env` no longer supplies credentials. The redundant CLI-startup dotenv read is removed. This patch also packages the canonical `oo` useful skill and corrected subscription hint from #1379, plus the pypdf 6.16.2 lockfile security update. No browser product changes. Product/test/docs forward-integration is tracked in #1380.)
- 1.7.1 (**a framework-correctness patch with no browser product changes.** OpenRouter `sk-or-` keys are detected before generic OpenAI keys; Outlook reuses usable Microsoft access tokens and distinguishes OpenOnion login from Microsoft re-consent; protected-file refusals carry truthful tool-failure status without overwriting the file; and max-iteration runs retain exit code 1 while reporting `✗ incomplete` instead of `✓ complete`. Each constituent fix passed the full Linux, Windows, and macOS matrices, including the unchanged real-browser regression gates.)
- 1.7.0 (**OIP Work Rooms are ready for stable use as remote Codex and Claude Code clients.** This promotes the product source accepted as RC12: authenticated Direct/Relay sessions; attributed provider conversation and a persistent composer; action-summary-led activity with expandable details; native provider permissions bounded by the outer Host ceiling; approval, Stop, follow-up, terminal settlement, restart, and reconnect without duplicate input; invocation-scoped invite onboarding; real Co-browser download work; strict C11/C++20/Rust builds; Outlook attachment safety; the complete applicable 1.6.12 operational fix set; strict image-result validation; and safe configured headless command grants. The RC12 fixes and tests are also present on main/1.8. The coordinated reader is `@connectonion/react@0.4.3`; O Chat owns the presentation layer. Provider-specific follow-ups that do not invalidate the accepted candidate are tracked for 1.7.1.)
- 1.7.1 (**stable Agent outcomes and provider authentication fail honestly.** Max-iteration runs and refused file-tool work report incomplete/failed outcomes instead of success; Outlook reuses valid Microsoft tokens; and OpenRouter credentials are identified before OpenAI routing.)
- 1.7.0rc12 (**the final candidate must contain the fixes found while preparing Stable.** RC11 exposed two release blockers after its public gate: truncated image-looking tool text could crash the image formatter, and unattended Auto ignored deliberate command grants when no approval channel existed. Image candidates now require strict decoding plus complete PNG, JPEG, GIF, or WebP structure; headless Auto restores configured `co browser ...` and `co status` workflows while deployment, publication, credentials, destructive actions, and broader legacy `co *` effects remain fail-closed. Both fixes and their tests are also forward-ported to main/1.8. This is a new opt-in candidate, not an unchanged RC11 promotion and not Stable/Latest; its exact public bytes must repeat the affected image and unattended-browser acceptance before Stable can proceed.)
- 1.7.0rc11 (**the complete 1.6.12 operational fix set now reaches the 1.7 release line.** An ancestry audit before Stable promotion found that RC10 lacked server-region selection, scoped mailbox share/unshare, explicit provider network bounds, Outlook inline-signature filtering, the AI implementation contract, template-first delivery guidance, and permanent release-evidence tooling. Each applicable behaviour, test, and contract is now forward-ported without copying 1.6 version metadata; the same missing subset is repaired on main/1.8. This is a new opt-in candidate, not an unchanged RC10 promotion and not Stable/Latest. Its exact installed public bytes must pass the complete `co ai` + `co browser`, native Codex/Claude Code, Stop/reconnect, compiled-language, responsive-layout, and permanent-evidence gate before Stable can proceed.)
- 1.7.0rc10 (**native-provider completion is now a terminal settlement boundary for the parent Workroom.** RC9's installed-wheel gate proved that Claude Code could finish its real project while the parent opened another outer tool chain and stranded the composer. After Codex or Claude Code returns, the Agent now asks only for a concise final response grounded in the recorded provider result; one attempted non-provider tool batch is discarded and retried once, while a repeated attempt fails explicitly so Host can publish a terminal outcome. The exact installed candidate passed invite onboarding, real Co-browser work, strict C11/C++20/Rust, native Codex and Claude Code projects and provider-scoped Stop, Codex permission ceilings, voice recovery, outer Stop, reconnect, responsive layout, and review of 28 hashed screenshots with O Chat `aa435040be6166dd946afff9cee63b59cfb68057`. This is an opt-in RC10 testing candidate, not Stable/Latest; its exact public bytes must repeat the same complete gate before unchanged promotion.)
- 1.7.0rc9 (**native-provider completion can no longer leave the parent turn hanging indefinitely.** RC8's exact live gate completed real browser work, compiled-language agents, Codex permission/Stop flows, and a real Claude Code project. Claude returned successfully, but the following parent-model settlement never completed, leaving the Work Room stopped without a composer. Post-Codex and post-Claude settlement calls now have a 90-second bound, abandon late results, and make one grounded concise retry before failing explicitly. This is an opt-in RC9 testing candidate, not Stable/Latest; its exact public bytes must repeat the complete end-to-end gate before unchanged promotion.)
- 1.7.0rc7 (**successful tool work can no longer strand a hosted turn without a usable final answer.** RC6's exact public Claude Code gate produced and independently passed the requested C11 project, but the parent model's next response contained no user-facing text. The provider had completed; the outer conversation never received a valid terminal assistant message, so its composer stayed unavailable until the bounded gate timed out. The Agent now makes one bounded recovery call asking for a concise conclusion grounded only in recorded tool results. A second empty response fails explicitly instead of inventing success or emitting an unusable empty terminal outcome. This is an opt-in RC7 testing candidate, not Stable/Latest; the exact public bytes must repeat the complete gate and prove the parent handoff plus Claude Workroom continuation.)
- 1.7.0rc6 (**a Work Room continuation now carries the complete bounded outer permission state, not a mode name without its budget.** RC5's exact public Codex Stop gate found that the isolated provider-only session copied `full-access` but omitted its required positive `turns_left`; canonical validation correctly degraded that malformed copy to Auto, so `session_sync` made the browser say Auto while the durable Host and provider ceiling still retained Full Access. Direct Codex and Claude Code continuations now copy the Host-validated mode and its unchanged remaining budget together. They neither extend nor consume the outer COAI grant, and malformed Full Access still fails closed. This is an opt-in RC6 testing candidate, not Stable/Latest; the exact public bytes must repeat the complete gate and prove that Stop preserves the real outer mode until an acknowledged Full Access → Auto transaction disables provider Full Access.)
- 1.7.0rc5 (**an outer permission change now has one observable provider-authority result: its final committed ceiling.** RC4's real native Codex Stop gate found that a terminal continuation without a permission catalog could make one Full Access → Auto transaction stream an individually valid but stale Full Access repair before the final narrowed snapshot. The Host now commits the requested outer mode before reconciling provider permissions and emits at most one final revision per affected Work Room. Pairs with O Chat PR #232 head `5b381f5a9627b50015ea551f97837e55e1a75abf`, which keeps the newest Host-verified catalog, conversation, and composer visible after completed, failed, or stopped continuations while replacing it immediately with any newer narrowed snapshot. This is an opt-in RC5 testing candidate, not Stable/Latest; the exact public bytes must repeat the complete native Codex/Claude, provider Stop, downgrade, reconnect, browser, compiled-language, responsive UI, and design-review gate in #792 before promotion.)
- 1.7.0rc4 (**the remote Codex and Claude Code Work Rooms now keep provider-native permissions, attributed conversation, a persistent composer, live action summaries, and truthful terminal state through long coding runs.** The accepted branch corrects outer-to-provider permission mapping, prevents stale provider Full Access after an outer downgrade, makes hosted Claude working directories optional, and coalesces superseded transactional session snapshots so an approval or terminal composer is not trapped behind megabytes of old state. Exact installed-candidate acceptance passed fresh invite onboarding, real browser work, strict C11/C++20/Rust, native Codex and Claude Code, provider follow-up, Stop, reconnect, and manual review of 22 hashed desktop/tablet/mobile screenshots. Pairs with `@connectonion/react` 0.4.3-rc.0 and O Chat PR #232 head `ba295727e41adaaf6c4be2fcbfad9bcc74841b2c`. This is an opt-in RC4 testing candidate, not Stable/Latest; #792 remains authoritative for the coordinated publish and unchanged-candidate window.)
- 1.7.0rc3 (**an invited Work Room owner can now apply its own provider profile without becoming a Host administrator.** Exact installed RC2 browser evidence proved that the signed request reached Host but was rejected only because the session owner was correctly a `contact`; provider profiles are ordinary session execution controls under #1054, while trust mutation, deployment, configuration, and privileged logs remain admin-only. Host still verifies the exact signed session owner, trusted actor level, latest durable revision, advertised option, outer COAI ceiling, and separate Full Access confirmation before acknowledging a change. Pairs with public `@connectonion/react` 0.4.3-rc.0 and the O Chat permission gate at `c19d1c4cfefd3daea44ee3a852cf7399728c8dd5`. This is an opt-in RC3 testing candidate, not Stable/Latest: the same exact-artifact gate must prove Read Only → Ask for approval and every remaining item in #792 before unchanged promotion.)
- 1.7.0rc2 (**the Work Room now preserves the native provider permission model instead of hiding it behind the outer Host mode.** Codex exposes Read Only, Ask for approval, Approve for me, and Full Access while keeping sandbox boundary and reviewer distinct; Claude Code exposes its own Plan, Default, Accept edits, Auto, and Bypass permissions profiles. Every change is owner/operator-authorized, bound to the latest durable invocation revision, acknowledged before the browser updates, limited by the outer COAI ceiling, separately confirmed when elevated, and applied only to subsequent provider work. Pairs with public `@connectonion/react` 0.4.3-rc.0 and O Chat `88ba1a362ce299942268275785b628dfe2cd96e9`, whose final-head desktop, tablet, mobile, and continuous invite/mode/Control Center evidence passed after the stale 1.6.11 fixture was corrected to name 1.7. The exact oo-api gate commit `352df6e` is deployed with OpenAI and Gemini healthy; the Anthropic live credential remains an explicit external stable-release blocker. This is an opt-in RC2 testing candidate, not Stable/Latest: it must pass the complete exact-installed RC2 acceptance and stability window in #792 before unchanged promotion.)
- 1.7.0rc1 (**the frozen 1.7 feature train enters its synchronized release-candidate window.** Core preserves backend-normalized cache-read, cache-write, uncached-input, provider/model, pricing-tier, and server-cost fields so the unchanged candidate can prove exact managed-usage reconciliation after the backend gate deploys. The paired Work Room remains a real remote Codex or Claude Code client: attributed user/provider conversation and the provider-targeted composer stay present through work, approval, reconnect, Stop, and terminal states, with unavailable input disabled and explained instead of removed. The release harness now requires real `co ai` to drive real `co browser` search and attachment download, then independently checks a strict report and fixture-observed requests alongside C, C++, Rust, native Codex, modes, restart, reconnect, screenshots, sanitized logs, and fail-closed UI review. Pairs with `@connectonion/react` 0.4.2-rc.0 and O Chat `5ae76ed7d604ea2c38144ed0b28150876b7ad821`. This is an opt-in testing candidate, not Stable/Latest: every remaining backend, provider, platform, upgrade/rollback, provenance, security, and UI gate in #792 must pass on this exact artifact before unchanged promotion.)
- 1.7.0b10 (**Work Room is a real remote Codex or Claude Code client, and a release run can authorize itself without borrowing a machine-wide login.** `co ai --invite-code` now scopes a temporary invite to one invocation; browser automation recovers after a timed-out page without wedging its daemon; Control Center status stays live; Codex and Claude Code preserve their attributed user/assistant conversation and continue the exact provider session from the Work Room; isolated browser profiles no longer replace the process home. Pairs with O Chat `2f214726b0812259e66a21c266ec43694010c04b`, whose 1440px, 768px, and 390px evidence shows the running summary, attributed conversation, and provider composer without a false focus rectangle. This Beta exists to repeat the complete temporary-invite, permission-mode, native Codex, reconnect, Stop, and exact-artifact publication gate before 1.7 advances.)
- 1.7.0b9 (**hosted Codex and Claude Work Rooms now keep workspace paths private at the first public validator.** The exact public 1.7.0b8 run proved that the first-class coding-agent plugin validates `cwd` before the native adapter fixed in Beta 8, and its separate error still carried the Host root. Both plugins now return the same categorical missing, file, and outside-workspace messages without configured roots, requested paths, or symlink targets; sensitive-looking plugin fixtures cover both providers. This Beta exists to repeat the leaked failure through the immutable public artifact, then finish Claude Stop and reconnect acceptance in #1109.)
- 1.7.0b8 (**Claude Code workspace failures now describe the failed action without exposing Host paths.** Boundary validation still rejects missing, non-directory, and outside-workspace targets before Claude launches, but the public error omits configured roots, requested paths, symlink targets, and operating-system exception text. Sensitive-looking regression fixtures prove those values stay private across every failure category. This Beta follows the public 1.7.0b7 run that exposed the leak and exists to repeat Claude failure, resume, Stop, and reconnect through the exact immutable artifact before #1109 advances.)
- 1.7.0b7 (**a completed Codex Work Room can continue in the room that owns its decisions.** An owner- and revision-validated terminal follow-up consumes a one-shot Host capability for only the outer `codex` wrapper, while every Codex-native command and file approval remains visible and mandatory. The regression uses the real Agent and approval plugin, negative cases prove the capability cannot authorize another tool or survive for a later call, and a real O Chat candidate run resumed the native thread, approved two native operations, wrote exact `CONTINUATION_OK\n` bytes, and completed at desktop and mobile widths. This Beta exists so the same continuation path can be repeated from the immutable public artifact before #1109 advances.)
- 1.7.0b6 (**tool activity now says what is happening instead of inventing why.** Core asks current models for a bounded action `summary`, carries it through live and replayed traces, strips presentation metadata before ordinary tool execution, and remains compatible with old calls and tools that own a real `summary` argument. The public `@connectonion/react` 0.4.2-beta.2 reader and production O Chat surface were deployed before the writer; the compact status/action/duration row keeps raw tool names, arguments, and results available on demand. This Beta exists to exercise that corrected contract through exact public artifacts before 1.7 advances toward RC.)
- 1.7.0b5 (**headless Auto now keeps the same workspace boundary as hosted O Chat.** The deterministic policy still allows safe workspace edits, but outside-workspace reads and writes, unknown tools, and every operation that would require a person now fail closed when no approval channel exists; explicit bounded Full access remains the escape hatch for trusted work. This Beta follows the public 1.7.0b4 artifact test that exposed the boundary mismatch, and it will not advance until the exact public artifact repeats both the denied Auto write and successful bounded Full access acceptance paths in #792.)
- 1.7.0b4 (**Outlook replies can now carry attachments without breaking scheduled-reply compatibility.** The CLI accepts repeatable `--attach`/`-a` arguments, the Python API keeps the existing third positional `send_at` argument while adding keyword-only attachments, and immediate or scheduled Microsoft Graph replies share the established validation, 3 MB limit, and base64 encoding path. The exact reviewed change passed 99 focused tests and the full 11-job cross-platform release-branch matrix, with live Outlook.com evidence on the source PR. This remains a beta while the exact public artifact repeats the release-control acceptance window in #792.)
- 1.7.0b3 (**the final two bounded Beta backports now have real acceptance evidence.** `co browser do` keeps model waits in the calling process so the shared daemon remains responsive to status and concurrent page commands, with restart guidance covering old/new daemon protocol boundaries; Outlook attachment downloads preserve byte-distinct files that share a sender-provided filename instead of overwriting either one. Both fixes passed their focused suites, the full cross-platform matrix, a real browser concurrency run, and a real Microsoft Graph duplicate-attachment draft smoke. This remains a beta while the combined public artifact completes the release-control acceptance window in #792.)
- 1.7.0b2 (**the 1.7 mode and release-outcome contract is now exercised end to end.** `co ai` and its OIP clients share canonical Read only, Auto, and Full access modes, including explicit full-access turn budgets and safe mode changes within one live session; reaching `max_iterations` now reports an incomplete outcome and exits nonzero instead of looking successful; deployed invite diagnostics name the real environment path; and OAuth URLs remain copyable on one line. The coordinated React beta and O Chat production build passed the real Rust-agent browser acceptance flow before this cut. This remains a beta: Outlook attachment-collision and browser-daemon lifecycle backports continue through the release-control gate in #792.)
- 1.7.0b1 (**the first 1.7 beta: the feature train is frozen.** Everything the eighteen alphas built — ACP with resumable sessions, ordered updates, official SDK conformance, tool approvals and MCP tools; the authenticated WebSocket gateway and native transport discovery; the `co ai` coding orchestrator with progressive todos, Codex and Claude Code delegation, hard-stop, and resumable JSON sessions; audience-scoped HTTP routes; the OIP Work Room envelope with per-invocation state revisions and correlated Stop acknowledgements — is now feature-complete. From here the 1.7 line accepts stabilisation fixes only; new feature work targets 1.8 on `main`. Cut from the exercised a18 lineage with no code change beyond the version. The beta gate (#894: stdio, WebSocket, browser, and security conformance) was closed before this cut.)
- 1.6.12 (**the stable line absorbs proven operational work**: `co server new --region`, email share/unshare, explicit provider network bounds, Outlook attachment downloads, stronger implementation templates and FDE documentation, plus permanent visual release evidence.)
- 1.7.0a18 (**a native Work Room message is not outer-agent input**: direct Codex follow-ups now receive a successful OIP acknowledgement only after native `turn/steer` or resumed `turn/start` succeeds, so a browser retains its draft across a terminal race. Provider messages flow through the React reader without a hidden event drop, while O Chat reduces a long coding run to one current state, optional genuine preview, and one focused approval surface. A real native C11 implementation run completed through the provider lifecycle and its independently compiled six-fixture test suite passed. Pairs with `@connectonion/react` 0.4.2-alpha.16.)
- 1.7.0a17 (**a Work Room preview is evidence for one exact state, never a decorative stale image**: OIP provider lifecycle events now carry a per-invocation monotonic `stateRevision`; a browser Stop asks for the revision it observed and receives an ACK only when the Host proves that exact live state. Core introduces the bounded `provider_artifact` contract for a Host-owned PNG/JPEG capture, validates it again during session replay, and never invents a Codex thumbnail when no capture producer exists. Pairs with `@connectonion/react` 0.4.2-alpha.15 and O Chat's compact optional current-preview renderer.)
- 1.7.0a16 (**a Stop request is not a stopped provider**: OIP now correlates each browser Stop request to one live native provider invocation and replies with an explicit accepted/rejected acknowledgement. The browser waits for that acknowledgement, restores a clear retry action after refusal or loss, and treats the terminal provider event—not a local button press—as the authoritative stopped state. Pairs with `@connectonion/react` 0.4.2-alpha.14 and O Chat's verified Work Room Stop state.)
- 1.7.0a15 (**a Work Room is a concise, truthful summary rather than a terminal transcript**: native Codex and Claude Code now translate private lifecycle activity into a finite OIP Work Room envelope; a hosted native approval preserves only Core-verified decision copy and scope, and exact provider Stop closes only the selected invocation. `@connectonion/react` 0.4.2-alpha.13 normalizes that envelope while O Chat renders a compact parent card and a two-level Overview/Activity room with no fabricated thumbnail. A disposable localhost Host → native Codex C11 run exercised two manual approvals, strict compile/test verification, and a separate targeted Stop.)
- 1.7.0a14 (**an approval is not Codex execution time**: native Codex turns now pause their bounded active-work budget while an operator reviews a nested approval, so a careful review cannot leave the next safe step with an already-expired turn; hosted Codex defaults to a bounded 30-minute active budget for multi-step work, while cancellation and genuinely hung servers remain bounded. Pairs with `@connectonion/react` 0.4.2-alpha.11 and O Chat's deployed compact Work Room presentation.)
- 1.7.0a13 (**a long native coding run is now a live Work Room rather than an empty outer tool card**: Codex and Claude Code stream their provider lifecycle and child activity before the hosted outer tool commits, while the canonical trace remains transactional; cancellation sends only a transient terminal provider update and never leaks uncommitted state. Native Codex approvals carry safe exact provider correlation so the React client can render the decision on the correct card, and UI summaries use a bounded semantic activity view instead of a terminal transcript. Pairs with `@connectonion/react` 0.4.2-alpha.11.)
- 1.7.0a12 (**the OIP preview's native adapters and operator controls now survive real browser use**: Claude Code keeps its authenticated macOS identity and emits the same resumable Work Room lifecycle as Codex; Stop terminates a hosted Bash process tree instead of only abandoning its result; multimodal user messages pass through skill dispatch without dropping images; and public Chrome acceptance covers one-time onboarding, approval rejection and Allow once, cancellation with an operating-system process check, text and image attachments, reconnect, Codex and Claude Work Rooms, mobile layout, and exact React/Host session rollback across the alpha 9/10/11 window. Includes the stable 1.6.10 line.)
- 1.7.0a11 (**OIP 0.1 upgrades one side at a time instead of requiring an atomic frontend/backend deploy**: descriptor-less 0.1 peers remain readable through the bounded 1.7.x window, Direct and Relay share the same compatibility gate, unsupported versions fail once without reconnecting, and content-free compatibility telemetry records only transport, classified peer profile, and outcome. DD-053 now requires reader-before-writer releases and defines the earliest date/version at which a legacy reader can be removed. Includes the stable 1.6.10 CJK browser-input fix.)
- 1.7.0a10 (**an equivalent live OIP reattach re-authenticates identity without re-authorizing or reinitializing the same connection**: after alpha 9 proved continuity, public fresh-session and Codex Work Room acceptance found that first Send or a provider follow-up could race another CONNECT through the still-live relay queue. Reattach now freshly verifies signature, recipient, replay claim, caller, capability, protocol, session, and current blacklist, then republishes the already-derived mode/profile/dashboard authority without repeating mutable onboarding, contact, admin, or permission-policy reads. A missing local trust file can no longer prevent INPUT after a successful CONNECT.)
- 1.7.0a9 (**reloading an OIP session keeps the authenticated relay continuity without weakening the connection boundary**: when a fresh browser WebSocket reaches the still-live logical relay queue, an equivalent freshly signed CONNECT now reattaches only if caller, recipient, signed-command capability, OIP protocol, and application session are unchanged. Any mismatch and signature replay remain rejected; CONNECTED is republished without duplicating a running-session forwarder, so a completed Codex Work Room no longer turns into `already authenticated` after refresh.)
- 1.7.0a8 (**an open Codex Work Room keeps its exact provider thread for the first real task**: because Codex does not persist a rollout until its first turn, open-only app-server processes now remain alive behind a bounded, expiring registry. The first Work Room follow-up claims that same thread ID, streams normally through OIP, persists the rollout, and then closes the process; real-Codex and browser acceptance cover the path that alpha 7 exposed.)
- 1.7.0a7 (**an explicit Codex request always opens the native Codex adapter**: `run`, `use`, `start`, `open`, slash-command, delegation, and Chinese Codex requests are routed deterministically before the model chooses a tool. Opening Codex without a task creates or resumes the native session without inventing a prompt; an OIP-visible guard rejects direct Codex launches through shell tools while leaving ordinary shell mentions alone. The same provider session, activity, approval, terminal status, and Work Room card remain correlated through OIP.)
- 1.7.0a6 (**the latest stable fixes move forward without reopening the browser boundary**: merges the exact `v1.6.9` stable line into the OIP-only preview, including authenticated-contact approvals, consistent deploy identity and runtime-state preservation, safe redirects, non-mutating mail reads, and explicit Claude Code grant reporting. Codex and Claude Code remain native adapters translated into OIP at the provider edge.)
- 1.7.0a5 (**one OIP browser protocol and two native coding adapters**: the abandoned alternate transport, generic coding-agent edge, SDK dependency, CLI flags, gateway, exports, tests, fixtures, and product docs are removed. `co ai` serves OIP 0.1 over `/ws`; `@connectonion/react@0.4.2-alpha.4` owns the browser client; Codex and Claude Code remain native provider adapters. Fresh installations mint one private owner invite and reveal it only through `co keys --reveal`.)
- 1.6.11 (**a stable Control Center and an explicit Auto profile**: Host-mode state remains server-owned while the `:workspace` Auto profile deterministically permits only reversible workspace work and focused verification; external effects request review and destructive or credential actions are rejected. The OIP Host transaction remains the authority for Read only, Auto, and bounded Full access, while legacy Plan remains a separate workflow.)
- 1.6.10 (**Chinese and other multibyte text reaches the browser intact**: the paste/input acceptance check once again measures active text safely instead of raising a `NameError`, with a packaged Chrome E2E proving the full CJK value.)
- 1.6.9 (**invited contacts can do normal work without becoming administrators, and the stable deploy/runtime boundary is consistent and recoverable**: contacts can approve their own authenticated tool work and use operator-preauthorized execution while admin-only control paths stay protected; owned-server deploys bind tokens, mailbox and advertised address to the key actually retained on the server and preserve gitignored runtime state; append, `tee` and ordinary command-output redirects no longer trigger authoring retry loops; agent mail, Gmail and Outlook preserve unread state unless `--mark-read` is explicit; and Claude Code `allowed-tools` declarations are reported instead of being silently ignored or unsafely imported.)
- 1.6.8 (**the stable release can finish long work, avoids hidden model calls, traverses full inboxes, and gives a fresh owner a private door**: `bash` and `Shell` honor caller-provided timeouts beyond ten minutes and raise on expiry; `co ai` evaluation is opt-in and retained session records are bounded; received mail now supports 1–1000-message pages plus offsets against the deployed backend; fresh `co ai` setup creates one private owner invite without printing it; and deployed agents keep their own identity instead of inheriting the operator's credentials. This supersedes the unpublished 1.6.7 candidate.)
- 1.6.7 (**long agent work can finish, evaluation is opt-in, and inbox limits fail clearly**: `bash` and `Shell` honor caller-provided timeouts beyond ten minutes and raise on expiry instead of returning a success-shaped string; `co ai` no longer runs two eval-model calls unless `--eval` is supplied, while useful session records are bounded to the newest 500; received-mail requests validate the backend's 1–100 range locally instead of forwarding an unsupported value and surfacing HTTP 422.)
- 1.7.0a4 (**cache accounting becomes visible and billable**: Gemini 3.7 cached input uses its actual discounted rate, while console output, `co ai /cost`, the Textual status line, and managed-route usage preserve new input, cached input, output, and the final server charge. Provider-reported zero remains explicit and a cache hit is never invented; the SDK reports what happened instead of promising that implicit caching will happen on every turn.)
- 1.7.0a3 (**the coding-agent cards go live**: the preview pair that makes O Chat's live Codex/Claude Code cards work — this package ships the `coding_agents` plugin (`CodexPlugin`/`ClaudeCodePlugin`, first tagged in a2's tree but never included in a published artifact) and the `no-store` discovery header (#996) that a1 lacked, so O Chat connects. Pairs with `@connectonion/react` 0.4.2-alpha.3. OIP is the canonical browser protocol.)
- 1.6.6 (**the default model is Gemini 3.7 Flash, and the CLI stops hiding features**: every default — Agent, `llm_do`, `co ai`, transcribe — now uses `co/gemini-3.7-flash` (1M context; 3.6 stays available as rollback and explicit configurations are untouched). `co transfer <address> <amount>` exposes the peer-to-peer credit transfers the backend has served for months, with an explicit confirmation before anything irreversible and a history listing. `co email addresses` shows every address an account owns and the send `--from` ownership error names it as the next step. Next-step tips survive piping — they used to hide from scripts and AI callers, exactly the audience that needs them.)
- 1.6.5 (**a deployed agent runs on its own account, and the mailbox CLI behaves like a CLI**: `co deploy --to` no longer copies the author's identity keys to the server, so a deployed agent sends from its own mailbox and bills its own balance. `co email` failures exit 1 instead of 0, so scripted `send … && next` stops walking past failed sends. `co email send --from` chooses which owned address to send as, verified server-side. The mail skill was rewritten against a tested cli-skill-design methodology.)
- 1.7.0a2 (**an experimental browser/provider architecture was exercised and later removed**: it supplied the security, session, approval, permission, attachment, and provider-event lessons consolidated into OIP and the native Codex/Claude Code adapters in alpha 5. The useful provider lifecycle and fail-closed boundaries remain; the abandoned transport, generic edge, and SDK do not.)
- 1.7.0a1 (**the first 1.7 preview**: audience-scoped HTTP routes, Telegram messaging, safer attachment handling, and stronger credential ownership checks arrive. This is an opt-in preview; 1.6.0 remains the stable recommendation.)
- 1.6.4 (**`co gmail` reads malformed or unexpected HTML mail defensively** instead of letting one ordinary message break inbox listing.)
- 1.6.3 (**`co status` names the account commands actually use** and the source of each credential; billed boundaries refuse an inherited key that belongs to another project.)
- 1.6.2 (**an agent reads its own project trust configuration**: project discovery stops at the repository and home boundaries instead of silently treating global `~/.co` state as project state.)
- 1.6.1 (**the CLI fails closed instead of acting as the wrong account** when a working-directory `.env` shadows this machine's identity; Outlook HTML reads retain their links and malformed tokens no longer crash every command.)
- 1.6.0 (**safer remote agents and a cleaner credential boundary**: host identity and temporary session-status probes are signed consistently; relay profile updates reject stale or conflicting state; Microsoft OAuth credentials and refresh-token rotation stay on the CLI machine instead of being stored by the backend; project invite credentials are private and no shared default invite code is documented; email sending has traceable, tenant-scoped idempotency and resilient provider-error handling; paid mailbox upgrades can preserve the existing address and are charged atomically; portable skills, dependency floors, cross-platform tests, and exact-artifact release verification are hardened for a stable release.)
- 0.0.1b1 → 0.0.1b8 (Beta releases)
- 0.0.2 → 0.0.9 (Early production releases)
- 0.1.0 → 0.1.9 (Added multi-model support, CLI improvements)
- 0.2.0 → 0.2.9 (Documentation improvements, LLM refactoring, test coverage, CLI enhancements and fixes)
- 0.3.0 → 0.3.8 (Enhanced debugger, CLI status/reset, Windows support, email refactoring, network features, pytest migration)
- 0.4.0 → 0.4.1 (Automatic .env loading, event system, email API fixes, comprehensive CLI help)
- 1.0.0 → 1.1.0 (Stable release; cancelable scheduled email, scheduled replies)
- 1.2.0 (co browser multi-agent tab CLI: -t targeting, tab lifecycle, contention guard, exit-code contract, daemon race hardening; graceful interrupt; Patchright stealth pin)
- 1.2.1 (native Windows co browser via named-pipe transport; zero-setup chromium auto-install without admin; offline first-run hardening; windows-e2e CI)
- 1.3.0 (remote tool execution: remote.call / co call; codex tool via native app-server; agent balance in ANNOUNCE profile + /info; humanized browser input + stealth; Gemini 3.6 Flash; bash description optional; browser-workflow-skill-builder; security: tightened default remote-exec whitelist)
- 1.4.0 (co gmail and co gdrive: your own Gmail and Google Drive from the terminal, plus the GDrive tool; co skills link publishes bundled skills to Claude Code and Codex; Outlook contacts; OAuth fixes: both .env and ~/.co/keys.env are loaded, rotated tokens persist, Gmail refreshes every session; credentials no longer printed in CLI tracebacks; Gemini 3.6 Flash everywhere)

- 1.5.0 (agent Home pages: the host pushes `dashboard.html` over the agent WebSocket and chat clients render it beside the conversation, with a built-in dashboard skill; `co syno` for Synology NAS; `co ai` YOLO mode; `co ai` and the templates drive the browser through `co browser` instead of 40 in-process tools; agents can declare how long they need a tab; deploy polls the full build window and validates project names locally; hermetic unit tests)
- 1.5.1 (`co status` says where every API key comes from and flags keys defined in more than one place, with an opt-in `--reveal`; the project states Apache-2.0 everywhere, matching the LICENSE file)
- 1.5.3 (servers you own: `co server new/add/ls/check/ssh/forget/destroy` and `co deploy --to`, with an SSH key derived from the same recovery phrase; a deploy no longer reissues the agent's address, keeps its logs, seeds the deploying key as admin, and serves it over https on its own hostname; the agent's full picture now travels over the authenticated socket instead of the open `/info`, which had been publishing the operator's personal skills to anyone; `co skills list` and `co doctor` say which tier a skill came from and which ones will not survive a deploy)
- 1.5.5 (**the recovery phrase now derives a standard key**: identity moves from a bare `seed[:32]` slice to SLIP-0010/SLIP-0013, so the twelve words mean something to any wallet rather than only to ConnectOnion — existing installs keep working from `.co/keys/agent.key`, but recovering from the phrase now lands on a different address, and `co status` says so; `co deploy --to` stops rsyncing the project's `.env` as ordinary source and sends it as a root-owned 0600 file systemd reads, which had been putting the operator's OAuth tokens on the server in plaintext; a model whose name starts with "o" is no longer assumed to be OpenAI's; a tool schema keeps the constraints its function declares; passing a class where an instance was meant fails at registration instead of at call time; the skill in your project wins over the bundled one of the same name; `xray.trace()` prints again; and a malformed trust policy names the file it is in)
- 1.5.6 (**a project stops being tied to the machine that made it**: `AGENT_CONFIG_PATH` no longer travels as an absolute path into a file that gets deployed, cloned and handed to colleagues; an agent answers to the name you gave it rather than the template's; `co server new` declines instead of crashing when there is no terminal to ask; a server you were charged for reaches the registry even if the rest of provisioning fails; a second agent no longer takes the first one's hostname; and `co server fix-key` makes a machine that will not take your key recoverable)
- 1.5.7 (**a per-server SSH key derived from the recovery phrase**, installed beside the old one rather than replacing it; the relay heartbeat never sends a frame it cannot sign, which it had been doing with a monotonic clock the freshness check reads as decades off; and a released fix reaches the agent on the next deploy instead of the one after)
- 1.5.8 (**paid onboarding could not succeed, and failed open when it could not run** — the two halves of the same gate; a token that names another account is refreshed rather than reused; the deploy stamp follows what was installed rather than what was asked for; and the pin test asserts the real version instead of one it hardcoded)
- 1.5.9 (**Home becomes a control panel**: the page says what the agent has been doing, shows its address and trust, and is the starter itself rather than a copy that drifts from it; **an agent keeps its own schedule** in `.co/schedule.yaml`, run by the host every minute; and `<co-table>` is documented for agents that write their own Home)
- 1.5.10 (**a schedule that will never fire says so** — a hand-written file reaches production, and a dropped entry is otherwise indistinguishable from one that is not due yet; Recent stops saying the same sentence three times. Released as 1.5.10 rather than the 1.6.0 that was prepared: see the rule at the top of this file)
- 1.5.20 (**paid quota without an address change**: `co email upgrade plus --keep-address` raises an existing `@mail.openonion.ai` mailbox to the Plus monthly quota while preserving the exact sender address, so a mailbox that has reached the free limit does not have to abandon the address its users already know.)
- 1.5.19 (**OAuth and status calls cannot wait forever on a broken network**: every Google and Microsoft authorization request, including polling and credential retrieval, now has a bounded timeout; `co status` likewise stops waiting after 15 seconds instead of hanging indefinitely. This patch is cut directly from the exercised 1.5.18 release and does not include the unreviewed 1.6.0 candidate.)
  Published on [PyPI](https://pypi.org/project/connectonion/1.5.19/) and as [GitHub release `v1.5.19`](https://github.com/openonion/connectonion/releases/tag/v1.5.19); both carry the exact artifacts preserved by the release build.
- 1.5.18 (**the wheel acceptance test installs the wheel it was given**: the build environment already contains ConnectOnion while it runs the artifact test, so pip must force-reinstall the candidate into the child virtualenv instead of treating the outer copy as satisfying it; this carries the same email retry fix through the corrected release gate)
- 1.5.17 (**the artifact job uses package metadata that actually exists**: 1.5.16 referenced a nonexistent `requirements.txt`; this installs the declared `.[dev]` dependencies and builds the safe-send candidate successfully, then stops before PyPI when the wheel acceptance child environment incorrectly reuses that outer build copy)
- 1.5.16 (**the email retry candidate passes the full cross-platform suite**: every send uses a traceable request id and tenant-scoped idempotency key so retrying an uncertain response cannot send the same message twice; publication stopped safely before PyPI because the artifact job referenced a `requirements.txt` that this project does not have)
- 1.5.15 (**the release runner can exercise what it built**: the tag job installs pytest and the package's runtime dependencies before running the wheel acceptance suite; 1.5.14 stopped safely before PyPI when that runner dependency was missing, so this carries the same email retry and security-hardening candidate through the repaired release path)
- 1.5.14 (**safe retries for email and a security-hardening test release**: every send carries a traceable request id and a tenant-scoped idempotency key through Connect, oo-api and Resend, so retrying an uncertain response does not send a duplicate; provider failures return stable JSON instead of hiding behind an HTML/JSON parsing crash; relay profiles and remote control frames are authenticated more strictly; credentials, deploy control files and generated projects are handled more defensively; dependency security floors are raised; and the release workflow now tests, preserves and verifies the exact artifacts it publishes; its first automated publish attempt stopped before PyPI because the artifact job itself had not installed pytest)
- 1.5.13 (**the Sent mailbox**: `co email sent` / `co email sent read <#>` and the `get_sent()` tool read back what the agent sent — recipient, status, provider message id, and the body — against oo-api's new /email/sent endpoints, closing the write-only asymmetry (#662) and making "did the server accept it?" answerable before a retry; `co syno login` probes past a candidate that answers 200 with an HTML page instead of dying on it (#736); and the relay imports websockets.exceptions explicitly, which websockets ≥ 14 no longer re-exports — the except that handles a dropped connection had been raising AttributeError at exactly that moment)
- 1.5.12 (**a backend blip is reported, not raised**: `send_email` and `co init`/`co auth` no longer crash with a JSONDecodeError when the gateway answers 5xx with an HTML page — the tool returns `HTTP <status> (the reply was not JSON)` so the caller sees the real status (#628, reported in production against 1.5.11); model pricing corrections including co/gpt-5 and the model our own agent runs on, and /cost totals now cover what the cost covers; `co browser` provisions a browser when a warm daemon says none is installed, runs headless where there is no display, and `co browser status` stops paying a second per call and says whether a browser actually exists; `co sub sync` survives a real published agent and no longer deletes a directory it did not create; reading an agent's logs no longer needs the key that pays for its models (#670); first run on a HOME that does not exist no longer ends in a traceback; a schedule entry can run a command, not only a prompt)
- 1.5.11 (**the dashboard stops claiming work succeeded when it does not know that**: `done` no longer covers a turn that failed, a failed entry says why, and an entry running right now says so; a turn that died with its process is not reported as running; a schedule entry does not start a second copy of itself while the first is still going; a relay reconnect no longer leaks a socket in CLOSE-WAIT; and the eval plugin stops billing a hardcoded provider)
- 1.5.4 (a deployed agent is reachable and controllable: it runs as the user that owns its files rather than root, `co` is on its PATH so `co call <address> co status` works, and the operator's own key is recognised by their agent's trust gate instead of being asked to onboard; a deploy that leaves the agent crash-looping now says so and prints the traceback, where it used to report success and a URL; `co server new` waits until the machine actually accepts your key before calling it ready, and clears the stale host key when a cloud address is reused; skills carry their own files but never their secrets, and `co skills copy --to-project` puts one where a deploy will find it; the test suite can no longer write to the operator's real ~/.co, which had silently replaced a live Outlook session with test credentials)
- 1.5.2 (Claude calls carry the system prompt again — Anthropic requests had been dropping it entirely and silently; `.co/docs/` is no longer empty on a PyPI install, the 194 docs files now ship inside the wheel)

## Files to Update When Versioning

Also update `MIN_VERSION` in `connectonion/handoff/replies.py` for each published
candidate: the recipient installation prompt is pinned to the sender's released
version and its own tag. The handoff acceptance test checks this separate floor.

Four files carry the package version, and `test_the_version_agrees_with_itself.py`
fails if they disagree — so a release that misses one is caught rather than
shipped.

1. `connectonion/_version.py` — `__version__ = "X.Y.Z"`. **The only literal.**
   `connectonion/__init__.py` reads it (`from ._version import __version__`)
   so that `co --version` need not import the package; there is nothing to edit
   there.
2. `pyproject.toml` — the `version` field. This is what the wheel carries.
3. `## Current Version:` at the top of this file.
4. `uv.lock` — the editable root package metadata; refresh it after a bump.

And one in the sibling docs repo, checked by the same test when it is beside
this one: `docs-site/lib/version.ts`. Stable releases update `STABLE_VERSION`;
pre-releases update `PREVIEW_VERSION` while the public site keeps advertising
the stable channel through `VERSION`.

The entry in the release list below is not optional either: a version with no
entry fails `test_every_release_has_an_entry.py`.

## Version Update Checklist

When releasing a new version:

- [ ] Update `__version__` in `connectonion/_version.py`
- [ ] Update `version` in `pyproject.toml`
- [ ] Update `## Current Version:` and add the release line in this file
- [ ] Refresh `uv.lock`
- [ ] Keep the one PyPI `Development Status` classifier aligned with the phase:
      Alpha for `aN`, Beta for `bN`/`rcN`, and Production/Stable for a final
- [ ] For every stable patch, open a dedicated forward-integration issue labelled
      `forward-port-required`. List every active higher release line (at minimum
      the current preview), the patch commits that apply there, and the PR that
      carries each one. Version-only metadata is not a product fix and must not
      be copied into a newer line.
- [ ] After PyPI has the release, sync the docs site from its tag:
      `python scripts/sync-from-release.py --framework <this checkout> vX.Y.Z`
      in the docs-site repo. It copies the CLI pages, the co wiki help, the new
      release notes and their assets, `releases.md`, and the channel in
      `lib/version.ts`; review what it prints and merge it as one PR. Updating
      `lib/version.ts` alone is how the site came to describe b12 while b15
      shipped (#1868).
- [ ] Draft or substantially update a Design Journal post for a feature-train
      launch, first beta, first RC, stable release, or material architecture or
      workflow decision. Maintenance-only patches need release notes unless
      they contain a reusable design lesson.
- [ ] Run the suite: `pytest tests/ -m "not slow and not real_api and not network"`
- [ ] Record the release's visual evidence: `python scripts/check_release_visuals.py vX.Y.Z`
      must pass — a reviewed image set under docs/releases/assets/vX.Y.Z/ (a
      per-release directory; the contract lives in `docs/releases/README.md`)
      for user-visible changes, or an explicit `no_visual_change` reason for a
      backend-only patch (#1124)
- [ ] Remove artifacts from older releases: `rm -rf dist/`
- [ ] Build package: `python -m build`
- [ ] Validate both current-version artifacts: `python -m twine check dist/connectonion-X.Y.Z.tar.gz dist/connectonion-X.Y.Z-py3-none-any.whl`
- [ ] Check what you built: `pytest tests/e2e/test_the_wheel_works_when_installed.py -m slow`
- [ ] Try the release's end-to-end run on your branch without publishing: start
      **Release end to end** from the Actions tab. `release.yml` runs the same file on the
      wheel it is about to upload, and publishes nothing unless every job of it passes.
- [ ] Review and merge the exact version commit, then create and push its immutable
      `vX.Y.Z` tag. Do not upload from a workstation in the normal release path.
- [ ] Let `.github/workflows/release.yml` prove the commit, build once,
      publish through PyPI Trusted Publishing, install the public package,
      compare public artifacts byte-for-byte, and create the GitHub Release.
      Its gate (`.github/scripts/release_test_gate.py`) accepts the main-push
      Tests run on the exact tagged SHA only when every job of it passed,
      waits up to 25 minutes for one still running, refuses to publish over a
      red one (re-run it, then retry with workflow_dispatch), and runs the full
      matrix itself only when the commit was never tested. The exact wheel is
      smoke-tested offline (`co --version`, `co --help`, `co init --yes`)
      before upload. Tag after main's Tests run is green and tag-to-PyPI is
      about 4 minutes; tag straight after the merge and it waits for that run.
- [ ] Confirm previews are GitHub Prereleases rather than Latest, normal pip
      installs remain on stable, and an exact pin alone
      (`pip install --upgrade 'connectonion==X.YbN'`) installs the preview.
      Never publish an install line with `--pre`: it lets pip take pre-release
      *dependencies* too, and 1.8.8b7's documented `--pre` line installed
      httpx 1.0.dev6, which crashed every remote call.
- [ ] After PyPI and the GitHub Release are visible, publish the docs-site
      version state and Design Journal. Verify the canonical URL, social and
      structured metadata, sitemap, AI-readable indexes, internal links, and
      mobile layout.
- [ ] After a stable patch is verified, forward-port every applicable fix into
      every active higher line and close its `forward-port-required` issue only
      after those PRs merge and pass their own CI. No later preview, RC, or
      next-minor Stable may publish while such an issue remains open.

Replace `X.Y.Z` with the complete canonical version, including `aN`, `bN`, or
`rcN`. Manual workflow dispatch may retry an existing reviewed tag; it is not
an arbitrary-branch release path. This procedure has no workstation publication
path. Recovery must preserve the reviewed tag and artifacts and be implemented
as a separate reviewed workflow change, not an ad hoc second registry writer.

### Stable patches move forward

A forward-port tracker is required for patch PRs targeting a maintenance branch
such as `release/1.7` or `release/1.8`. A patch number alone does not create that
obligation: PRs targeting the repository's default branch, or feature branches
stacked toward it, already deliver to the newest line. Those PRs use `N/A —
mainline work` in the template's tracking field. All PRs still name a proposed
target version and estimated release window. A change targeting a maintenance
branch keeps its tracker open until the applicable higher lines have evidence.

A stable patch fixes the oldest supported line first; it must not make the
newest testable line older in behaviour. Once `X.Y.Z` with `Z > 0` is public,
each applicable product, test, documentation, migration, and operational fix
must be forward-ported to every active higher line, including the current
preview. Use reviewed commits or a focused PR and resolve newer-line conflicts
deliberately. Do not merge stable version numbers, channel metadata, or release
notes into the preview merely to manufacture ancestry.

The patch's dedicated `forward-port-required` issue is the durable ledger. It
stays open until every active line has either a merged PR with CI evidence or a
maintainer-reviewed explanation that the fix is inapplicable. The protected
release workflow refuses a new preview, RC, or next-minor Stable while any such
ledger remains open. Retrying an already-published immutable tag remains a
recovery operation and is not blocked by work discovered later.

The suite above it runs against the source tree, where every file is present
whether or not it is packaged. Nothing else looks at the artifact that goes to
PyPI, and a wheel has shipped without the documentation before — `co init`
reported ".co/docs/ (full documentation)" over an empty folder, which is what
the force-include note in pyproject.toml is about. That step installs the wheel
into a throwaway venv, outside the repo, and checks the data files the runtime
loads: the trust policies, the co_ai prompts, the project template, the docs,
and the `co` entry point.

## What Triggers Each Version Type

### PATCH (0.2.X)
Increment PATCH for:
- Bug fixes
- Documentation updates
- Small refactorings
- Test improvements
- Performance improvements (no API changes)

**Examples:**
- Fix authentication bug → 0.2.0 → 0.2.1
- Update wiki documentation → 0.2.1 → 0.2.2
- Refactor internal LLM code → 0.2.2 → 0.2.3

### MINOR (X.Y.0)
Cut a MINOR when:
- a body of work is finished being stabilised, and someone has run it end to end
- OR the API gained something worth announcing, backward compatible

Never because the patch counter got long. `1.5.11` is a fine version number.

**Examples:**
- Scheduler proven on a real deployment → 1.5.10 → 1.6.0
- Add new model provider → 0.2.5 → 0.3.0

### MAJOR (X.0.0)
Cut a MAJOR when:
- the API breaks
- OR the architecture changed enough that the old mental model no longer fits

**Examples:**
- Remove deprecated functions → 0.5.0 → 1.0.0 (breaking change)
- Complete API redesign → 0.7.0 → 1.0.0 (breaking change)

## Example Version Progression

```
1.5.7 → 1.5.8 → 1.5.9 → 1.5.10 → 1.5.11 → …
                                    ↓
                        proven end to end, so:
                                  1.6.0
```

The patch line runs as long as the work does. The whole number is a separate
decision, made by a person, about whether there is something to stand behind.

## Notes
- We moved from beta (0.0.1bX) to production (0.0.2)
- Each release increments the last digit by 1
- Nothing rolls over automatically — see rule 2
