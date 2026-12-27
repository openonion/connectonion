# The page was right there

`co rem search --in projects` lists a page as `projects/orchard-0a1b2c3d4e.md`. Type what you would say out loud, `co rem show projects/orchard`, and the answer was that no page matches. The ten characters at the end keep two projects with one name apart. Nobody remembers them.

`show` now takes the path without them. If two pages share the name, it lists both and leaves the choice to you.

Our tests passed on the first try. A copy of a real notebook did not. The page was found, and then the command crashed while printing the line under it. That line suggests what to run next, and it had kept the short name we typed, which the next lookup could not read. The small notebook in the test had no nightly schedule, so it never took that path. The test now checks the suggested command too.

Two other lines from the same report gave advice that could not work. With nobody waiting for review, REM said the notebook was empty and offered to build it again. With no model calls left for the day, a dry run told you to start the sync that would be refused. Both now say what is true.
