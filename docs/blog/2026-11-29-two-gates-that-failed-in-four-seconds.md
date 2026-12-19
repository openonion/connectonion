# Two gates that failed in four seconds

For most of a day, every pull request in the 1.9.7 queue was red, and the red had nothing to do with
the code. Two policy checks ran before any test: one wanted a dev-blog post in the diff, the other
wanted two lines in the PR body naming a target version and a release window. Each gave up in about
four seconds. On a page with fifty test jobs, four seconds of failure at the top looks like a broken
build, and the honest response — read the check's name — is the one a tired reviewer skips.

The cost was not the four seconds. It was that a dozen real results hid behind them: a caption size
one pixel over its budget, a calendar that had silently stopped a week earlier, a test that asserted a
file was untouched when crossing midnight is exactly what changes it. Nobody could see any of that
while the top of the page said the PR had failed for no reason they recognised.

So the release index we wrote today (`docs/acceptance/rem-1.9.7-release-gate.md`) starts with those two
gates, in a table, with their failure time. It says what each demands, that the blog one needs a story
rather than a changelog, and that a maintainer's `no-blog` label is the only waiver. Everything after
that is a per-PR claim with its number: 27 tests, 547 tests, `cmp` identical, three failures that also
fail on `main`.

What this teaches is smaller than it sounds. A gate that runs first is read first, so a gate that
fails for a reason unrelated to the code teaches people to distrust the colour. Naming the gate in
the release document is the cheapest fix we have: the next person who sees red at the top knows which
door to open, and the numbers underneath get the attention they were computed for.
