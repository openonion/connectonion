# A handoff without git

*2026-12-26*

`co handoff send` passes a piece of work to someone else's agent. On a computer that didn't have git, it stopped before it wrote a word:

```
FileNotFoundError: [Errno 2] No such file or directory: 'git'
```

The person was handing over a conversation. There was no repository in it, so why did git matter?

It was being asked for a name. A handoff says who sent it, and the easiest place to find a name is `git config user.name`. The same goes for the address where questions should reach the sender. Both were a convenience. When git had no answer, the code already coped: the handoff went out from "Someone". It had never been told what to do when git itself was missing.

Now a missing git counts as no answer, the same as an empty setting. If a Gmail or Outlook account is connected, its address is still used first, as before.

Looking for other places turned up one on the receiving side. When the sender's code is on no server, `co handoff accept` rebuilds the repository with git. It did that after telling the sender that the work was accepted. Without git it crashed at that point, so the sender believed the work had started and the recipient's agent never saw its instructions. It now saves the code, says that git is missing and how to rebuild the code later, and carries on with the brief.

The rest of the handoff code already asked whether git was there before using it. Now these places do too.
