# The level that could read your mail

A contact is supposed to be someone you invited: a client, a partner, a person you handed an invite code so they could talk to your agent. Measured on 1.9.7, that level could also read your mail and drive your browser, with no dialog anywhere.

The path was three ordinary-looking decisions stacked:

- `EXEC_REQUIRES` accepted `contact`. EXEC is the terminal-style fast path — no LLM, no session, no approval hook — so a whitelisted tool ran for whoever the trust layer had admitted.
- The shipped whitelist carries `Bash(co *)`, and the classifier called `co gmail search`, `co browser …` and `co env` ordinary commands. `co browser` is a general-purpose driver of the operator's **logged-in** browser: opening a page and reading it is reading the mail the browser is signed into.
- Approval belonged to the requester. A special class stopped for the owner only when nobody was connected (`agent.io is None`), and `external_effect` — the class `co email send` lands in — was not a special class at all, so a contact's session approved its own send.

Each one is defensible alone. `contact` as a B2B grant is a real product reading. `Bash(co *)` as "the safe CLI" was written when `co` was smaller. Letting a connected client approve its own work keeps the owner from being locked out of their own chat. Stacked, they hand an invited stranger the owner's accounts.

The fix keeps the level system and changes what each part means:

- EXEC and the Remote Browser gate now admit `admin` and `whitelist`. A contact converses and asks.
- `co browser` (everything but its own bookkeeping verbs) and reads of the owner's mail are `as_owner` calls, so they stop for the owner wherever they are reached from.
- `stops_here()` no longer looks at `agent.io`: a non-admin requester does not answer for the owner, connected or not. An `external_effect` call is held the same way.

Two costs are worth stating plainly. An owner who chats through a connected client and is not an admin will now be refused a special-class call; the answer is one `co trust admin add <address>`, and the refusal says so. And anything a contact used Remote Browser for stops working — that was the point, but it is a behavior change for anyone who shared it on purpose.

What this does not cover: tools a custom agent registers are not classified — an agent whose own tool reads mail will not be caught by any of this — and a whitelisted teammate is still trusted to run, just no longer to answer for the owner.

The measurement is nine lines of `_classify_single_command` output. The lesson is smaller than the bug: a level page that documents admission and leaves reach to be discovered is not a permission model, it is a guest list.
