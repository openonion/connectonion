# The PDF stayed behind

Someone handed a piece of work to a colleague with `co handoff`. The result of the work was a PDF. The note about it arrived: what it said, what was decided, what still needed checking. The PDF did not. It was a few megabytes, and a handoff carried 1.5 MB of code. The colleague had to write back and ask for the file by mail.

Raising the number looked like the whole job. Then we read what "carried" meant. A handoff sent the git patch of one repository. A PDF inside that repository went along as text that git makes from it, a third larger than the file. A PDF saved anywhere else, or in a folder git ignores, could not go at any size. The advice for that case was to run `git init` and commit it.

So there is now a plain way to say it:

```bash
co handoff send corin "the quote" --report report.json --file quote.pdf
```

The file goes as it is. `co handoff accept` saves it, checks it against what the sender approved, and prints where it is. Files and code share a limit of 50 MB. One byte over, and `send` stops before it drafts anything, names the file, and says how else to get it there.

Two surprises came from trying it at full size.

The first was in the credential check. It looks for `sk-` followed by sixteen letters, which is what an API key looks like. Git's text form of a binary file uses nearly every character on the keyboard, and across 50 MB that pattern turns up by accident in about three files out of ten. The old limit had kept anyone from meeting it. The check now skips those blocks, and the preview says a PDF was not checked instead of implying that it was.

The second was in our own retry code. An upload in thirteen parts should survive one dropped connection, and we had written that. A test that answered 503 once showed the retry never ran: we had attached it to `http`, and the library prefers its own entry for `http://`.

We ran the whole path on one machine, with two agents and a local copy of the server. A 40 KB file, a file of exactly 50 MB and a 50 MB PDF in a repository all came out with the checksum they went in with. The largest took seven seconds to send and three to accept, with no network in between. It has not yet run against the real server, which needs its own change first. Until that is live, a handoff over 5 MB is refused and nobody is mailed.

One thing to know before you approve a preview: a large file you left uncommitted in the repository used to be too big to travel, and now it goes. The preview lists it. `--no-code` leaves the code out and keeps the files you named.
