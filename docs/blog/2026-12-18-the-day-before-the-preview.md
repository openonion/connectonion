# The day before the preview

Twenty pull requests went into main on December 18, between the 1.9.8 release and the first 1.9.9 preview: Notion reads and writes, Jira and OneNote for REM, Outlook listening, a two-ring relationship graph, and a dozen fixes from outside contributors. Each one passed its own review and its own CI. Before cutting a preview, we ran every one of them again as a user would, against fake Notion, Jira, Microsoft and WhatsApp services, and asked three questions: does it work, does it make anything less convenient, and does it keep safety in judgement rather than in prompts.

Nothing needed a redesign. What turned up were the small things a reviewer reading one diff cannot see, because they only show when features meet. A read-only Microsoft account broke at its first token refresh, because the refresh checked scopes the refresh never asked for. `co notion show` listed rows with numbers and then refused the number it had just printed. A Jira project key with an underscore was rejected as malformed. `co whatsapp group ls --json` printed a friendly tip after its JSON, so a script piping it into `jq` choked. An attachment named with a colon could not be saved on Windows. The skill-link repair that now runs before every command could stop the command when one link was stuck.

The last change in, Antigravity as a harness, had the most interesting one. agy runs in a session of its own, so pressing Ctrl+C on `co ai` left it running, in a mode that executes commands, until its own timeout. Under REM it was worse: our deadline sat exactly where REM kills `co ai`, REM won that race, and the hung agy was orphaned. It now ends with `co ai`, and stops ten seconds after the timeout, well inside REM's thirty.

One fix is about where a reader lands. A shared notebook with nothing waiting hides To Do from its rail, but the logo and a bare address still opened To Do, a page the rail did not show. Now they open Memory, which is always there.

The test that kept failing at random in CI (#3800) had the same shape as a user tapping too fast: it clicked a link and counted the tabs on the very next line, before the page had drawn them. It now waits for what each click should show.

Everything here was run against fake services. None of it has met a real Microsoft tenant, WhatsApp account, Notion workspace, Jira site or Antigravity CLI yet, and that is what the preview is for.
