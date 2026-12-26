# Who reads the help page before you do?

*2026-12-25*

Every PR that changed a `co` command used to get a second opinion. A job in
CI handed the changed help pages to a model and wrote down what it thought.
It could not block the merge, because the same page can pass on one run and
fail on the next. So the author pushed, the job went green, and the opinion
sat in a summary two clicks away.

In October that job went green with no opinion at all: its account had run
out of credit. We taught it to say so. It still was not a place where anyone
answered the reviewer.

The person who can act on "this first line is unclear" is the one writing
it, and they often have a model open already. `co audit` can now ask that
one:

```bash
co audit co gmail --review --model claude-code
```

`codex` works there too. The question goes through each tool's own
non-interactive command, on the sign-in it already has. Claude Code gets no
tools and an empty folder, so what it knows about the page is the page.

The change sits in `llm_do`, one level below the audit, so a script can write
`llm_do("Summarize this log", model="codex")` as well.

We found one trap on the way. Ask a signed-out Claude Code for JSON and the
reply says `"subtype": "success"`. The field that tells the truth is
`is_error`. Without that check, "you are not signed in" would have come back
as the answer.

CI keeps the rules it can decide by itself: an example on every page, flags
that exist, a way back. The review now belongs in the pull request, next to
what the author did about it.
