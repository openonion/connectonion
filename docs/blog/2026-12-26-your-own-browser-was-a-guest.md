# Your own browser was a guest

`co ai` prints an invite code. You type it into your browser and you're in. A colleague types the same code and is in too. To the agent, the two of you were the same: a contact.

That caused trouble in both directions. The Trust Agent answers from the owner's rules only in the owner's own session, so it never answered in the owner's browser. And because some of those contacts were the owner, a contact who was connected could approve things that are the owner's to approve, such as a change to who is trusted. Closing that alone had been tried in a pull request, and it wasn't merged, because the first person it locked out was the owner.

So the agent has to know who it's talking to first. We expected to build that. Most of it was there already: `co rem open --live --pair` makes a link with a one-time code, and the browser that uses it becomes an admin. Our first version showed you such a code to type. That was one more thing to type, to fix something you had never noticed, so we held it back. But `co ai` already opens the browser itself, so the link it opens can carry the code. Nothing is typed.

With that in place the other half was one condition. The question "is anybody connected?" became "is this the owner?". On a real Host, a guest who approved a change to the trust list succeeded before and is refused now. The owner's browser and the owner's paired phone still approve it.

One cost remains. A browser that `co ai` doesn't open, such as the one on another laptop, is a guest until you open a pairing link in it once. The refusal gives you a command for it, with the address to paste.
