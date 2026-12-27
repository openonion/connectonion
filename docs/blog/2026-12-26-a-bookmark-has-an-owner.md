# A bookmark has an owner

*2026-12-26*

`co outlook` can hold more than one Microsoft account, and `--account` before a command picks the one to use. The docs say it works for every command. For waiting for new mail it did not.

`co outlook --account sam@partner.example receive` starts a background listener if none is running, then waits. The listener is a new `co` process, and its command line was built without the account. So it quietly watched the default mailbox, while the person waited for mail to Sam.

Fixing that uncovered a second problem. The listener saves a bookmark, a link from Microsoft that means "continue from here", under the name of the folder. Every account's own inbox had the same name: mine. Two accounts taking turns would each pick up the other's bookmark, and a bookmark belongs to one mailbox.

Bookmarks are now saved under the account's address. That raised the question of the ones already saved, with no address on them. The default account takes over the old one. Any other account takes only its time and asks for the mail since then. If the bookmark was its own, nothing is missed. If it was not, it may get a few older mails once.

There is still one listener and one queue per computer, so two accounts are not watched at once. We tested with invented accounts and no real mailbox. "Mine" is a fine name for something until a second person uses the same shelf.
