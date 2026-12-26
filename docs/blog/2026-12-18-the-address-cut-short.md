# The address cut short

A handoff session copy carried a contact written as `name@gmail`, with no `.com` after it (#2531). The same person's full address had already become `[email removed]`. This one went through, because the address rule only knows the full shape `user@domain.tld`. REM's fact pages produce the short form when a mail header is cut before its ending, and any session that reads those pages quotes it back.

An outside contributor proposed the obvious fix: teach the address rule a list of mail hosts that may appear without an ending, gmail, outlook, yahoo and a dozen more (#2599). Running it showed where that road goes. `alice@gmail.` at the end of a sentence still slipped through, because the period stopped the match. `name@qq` and `name@163` were not on the list. And the sender's own `dana@yahoo` was masked when the kept address was `dana@yahoo.com`. Each fix would mean another entry or another special case, and the list would never be finished.

The handoff already has a reader that does not need a list. Before the preview, the sender's own coding agent reads every sentence that would leave and removes what is private about a person, and "their contact details" was already one of the things it looks for (#2500). A model sees `name@gmail` for what it is: a way to reach someone. So the change is one line in that prompt, saying that a contact written incompletely, an address cut short or a number missing digits, still points at the person.

The address rule stays as it is, for the shapes it handles well. Shapes that come in pieces go to the reader that understands them. We have not yet run a real handoff through Claude Code and Codex with a cut-short address in it; that is the first thing to check on the next preview.
