# agy's model names carry an effort

Yesterday's post on `agy` ended with two things nobody had checked: what agy does with an `--effort` its model lacks, and what a real run looks like. A real run answered both, and turned up a third thing that mattered more.

`agy models` lists four names: `gemini-4-hydrogen-low`, `-medium`, `-high` and `-xhigh`. They look like four models. They are one model, `gemini-4-hydrogen`, at four efforts. agy accepts the bare name with `--effort high`, and it accepts `gemini-4-hydrogen-high` with no `--effort` or with `--effort high`. What it refuses is the two disagreeing: `gemini-4-hydrogen-high --effort low` ends the turn at once with an error saying the two conflict.

That combination was not hypothetical. REM keeps a model and an effort per level, and since yesterday it sends both. A level set to `gemini-4-hydrogen-high`, the name REM's own picker offered, with the default effort of `medium` failed every turn. Nothing in the config looked wrong, because in Codex's world a model name and an effort are separate things.

So the adapter now reads the name the way agy means it. When an explicit effort is given, the effort suffix comes off the model and the bare name goes to agy: the effort the caller asked for wins. Without an effort, the name goes through whole, so `antigravity/gemini-4-hydrogen-high` in a Host's config keeps working; the Host has no other place to say the effort. Only a last word that is one of agy's efforts counts as a suffix, so `gemini-4-flash-lite` stays `gemini-4-flash-lite`.

The model list changed to match. REM's picker now shows `gemini-4-hydrogen` once, and the effort is chosen where every other runner's is, in `efforts.levelN`. That leaves no picker where the two can disagree.

The other open question has a plain answer: asked for `--effort max`, gemini-4-hydrogen refuses and lists the four it has, low to xhigh. agy says so itself, so co passes the choice through rather than keeping a table of which model takes which level.

What we measured: the three new unit tests fail on yesterday's code and pass on this one, and the related REM and `co ai` tests still pass. The live checks ran against agy 1.6.0 before the account's weekly Antigravity quota ran out, much of it spent on REM's model checks, which make several calls each.
