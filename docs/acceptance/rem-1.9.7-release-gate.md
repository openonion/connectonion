# REM 1.9.7 release gate

What has to be true before 1.9.7 ships, what evidence stands behind each claim, and what is still
missing. Written on 2026-11-29 against `main` = `f8bb2778d` (1.9.7rc35).

This is the human-readable index; the proof for each line is in the pull request it names.

## The two gates every PR must pass

These are repository policy, not taste:

| Gate | What it requires | Fails in |
| --- | --- | --- |
| `blog-gate` | the diff adds or updates a file under `docs/blog/` — a Design Journal story, reviewed for narrative arc — or a maintainer applies the `no-blog` label | ~4 s |
| `labels-and-release-target` | the PR body literally contains `**Proposed target version:**` and `**Estimated release window:**`, with values that are not placeholders | ~4 s |

Both fail before a single test runs, so a red status can mean "no blog post" rather than "broken
code". Read the failing check's name first.

## What ships in 1.9.7

| Area | PR | What it settles | Evidence |
| --- | --- | --- | --- |
| Models, discovery | #3500 | `co rem models` asks every provider once; a save refuses a model its runner cannot run, and names the fix | 27 new unit tests; config byte-identical after a refusal |
| Models, UI | #3502 | Settings → Models: five levels, one stage at its own model, one-click switch, undo that restores three files byte for byte | 55 unit tests; switch → undo → `diff -u` empty, `cmp` identical |
| Prompt cache | #3507 | a reused tool-call id no longer rebuilds the cache mid-session; `co rem capture` reads the compaction hook's stdin | 8 tests, red on `main`; 187 LLM/agent tests |
| Memory pipeline | #3511 | mail and chat choices reach Abstract; a stated rule can become a principle; a confined worker can write memory | 7,999 passed / 14 skipped / 3 failed (all three fail on `main`) |
| Agenda | #3512 | a calendar block is today's only while the day it was read for is today | new test fails on pre-branch code (`[] == ['google','microsoft']`); 57 calendar tests |
| Today | #3513 | the top is at most four summary rows with a source mark, and the detail opens beside them | 547 unit + 3 browser tests; the visual system's caption/leading budget only goes down |
| Funding | #3541 | every provider says whose money it spends; credits and the runner's plan are read, the rest say why they cannot be | 11 funding tests, 157 models/funding tests; live run reads the credit balance and the plan's used percentage |

## The rule the tests follow

- A new test is named for the symptom, not the function:
  `test_a_block_saved_on_an_earlier_day_is_read_again_and_never_served_to_today`.
- A fix shows red first. Either the test fails on `main`, or the PR pastes the failing assertion from
  the branch before the change.
- Counts are printed, not summarised. "57 passed" is evidence; "tests pass" is not.
- What was **not** run is written down: browser suites that would not start, a full `-k rem` sweep
  stopped early, a path never executed.
- Screenshots of the real notebook live in `docs/acceptance/artifacts/` and are linked from the PR.

## Still open before release

1. **#3496 PR3 — enforcement.** #3541 reads every funding source (own key, credits, Ollama local and
   cloud, the runner's plan); nothing yet stops a level because a balance is low, and no setting caps
   spend. That is the remaining half of the quota work.
2. **Browser coverage for Today and Models.** The Today drawer's keyboard path (Tab into a row,
   Enter, Escape) is asserted in DOM-level tests; the headless-Chromium truth suite runs, but the
   `co browser`-driven suites do not start on this machine (the WTF driver fails to install), so they
   are unverified here.
3. **A live-reader screenshot from a branch.** `co rem open` reuses the installed host on port 61019,
   so a branch's page can only be rendered as a snapshot until a host is started from that branch.
4. **Night curve (#3504)** and **Devices (#3506)** are written and accepted as 1.9.7 work but have no
   code yet.

## How to check this document

```bash
cd <repo>
for pr in 3500 3502 3507 3511 3512 3513; do
  gh pr checks "$pr" --repo openonion/connectonion | grep -c fail
done
```

A `0` for each is the gate; anything else, open the check that failed before the tests.
