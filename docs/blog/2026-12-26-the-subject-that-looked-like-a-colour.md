# The subject that looked like a colour

*2026-12-26*

A mail with the subject "clip [final].mp4" showed up in `co gmail inbox` as "clip .mp4". Our own handoff mails start with "[co handoff]", and in the list they had no start at all.

The library that draws our tables, Rich, takes styling from square brackets: `[red]` turns the text red. It has no style called "final", so it dropped the word and said nothing. A subject with "[/x]" in it was worse. That reads as the end of a style that never began, and Rich stops there. One such mail, from anybody, and the whole inbox was a traceback.

The nastiest version was in `co outlook send`. A copy address written as `J [/a] <j@x.com>` crashed the command on the line that prints who got the mail. The mail had already gone. What you saw was a failure, and the natural next step is to send it again.

None of this was unknown here. Several lines in the same files already escaped their text, each added after somebody was bitten in that one spot. The lines next to them did not. This time we went through nine command files and asked of every value: did we write it, or did somebody else? Mail, contacts, file names, skills, schedules and a model's answer all belong to somebody else.

We checked with made-up mails and a faked Google and Microsoft, not a live mailbox.
