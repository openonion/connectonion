# Your own browser was a guest

`co ai` prints an invite code. You type it into your browser and you're in. A colleague types the same code and is in too. To the agent, the two of you were the same: a contact.

That caused trouble in both directions. The Trust Agent answers from the owner's rules only in the owner's own session, so it never answered in the owner's browser. And because some of those contacts were the owner, a contact who was connected could approve things that are the owner's to approve, such as a change to who is trusted. Closing that alone had been tried in a pull request, and it wasn't merged, because the first person it locked out was the owner.

So the agent has to know who it's talking to first. We expected to build that. Most of it was there already: `co rem open --live --pair` makes a link with a one-time code, and the browser that uses it becomes an admin. `co ai` now shows a code of the same kind, for you, above the one for guests. You type it in the same box.

With that in place the other half was one condition. The question "is anybody connected?" became "is this the owner?". On a real Host, a guest who approved a change to the trust list succeeded before and is refused now. The owner's browser and the owner's paired phone still approve it.

One cost remains. If your browser came in with the invite before this version, it's a guest until you say otherwise. The refusal gives you the command and the address to paste.
