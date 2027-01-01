# An invitation to talk

If you give someone your agent's invite code, they can talk to it. That's what the word says.

It meant more. The same code let them run the agent's allowed commands directly, with no conversation and no question: `co call <your agent> co browser ...`. The allowed list has `co` in it, and `co` can open a page in the browser you're signed in to. A code for talking also lent out the browser.

A contributor's pull request had already closed this by turning contacts into talkers only. It wasn't merged. It would've locked out the owner, who had typed the same code into his own browser, and the colleague, who had no other way to be given more.

Both of those had to be solved first. The agent now knows its owner's browser, and an invite can say which level it is for. With those two in place, the change is one word taken out of a list.

Whoever is refused is told what to do about it. The message says that they are a contact, and names the command the owner can run to let them do more.
