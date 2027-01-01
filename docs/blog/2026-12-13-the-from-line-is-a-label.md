---
description: A signed node report can introduce one of your computers to another through the mailbox you already share. The From line is a label the sender chooses, so the whitelist asks for a second proof.
tags: [Network, Trust, Design]
---

# The From line is a label

Two computers, one person, and no shared address book. The laptop finished
`co init` and had a key. The cloud box did the same and had a different key.
Each one could reach the mailbox the person already reads. Neither one knew
the other's agent address, and copying sixty-six hex characters between them
by hand is how that address ends up one character off.

The mailbox is already the place both machines can see. A short report,
signed by the key it names, can sit there with the hostname, the tools, and
the address. The other machine reads it later. That part is ordinary.

The tempting next step is the one that goes wrong. The message says it is
from you, it is in your inbox, and the address inside is shaped like one of
ours. Put it on the whitelist. On a host whose trust is `strict`, that list
is the door. And the From line is a label the sender gets to write. Someone
else can send a tidy `[CO-NODE]` message with your address in the header and
their own key in the signature. Trust the header, and you have just handed
them the door.

What the signature actually settles is smaller. The address in the signed
block is an Ed25519 public key, and the signature checks against that key.
A stranger can introduce their own address. They cannot introduce yours.
Remembering a verified address as a contact is fair. Letting it run tools
is a different question, and the signature does not answer it.

So the whitelist waits for a second fact. The same signed bytes in Sent
Items, because that folder is the copy this mailbox sent. Or a hash of a
phrase both machines were given, with the phrase itself left off the page.
Or the owner naming that one address out loud. A request flag inside the
mail is just the other machine asking. A blocked address stays blocked
even when every other proof is present.

The test that holds the rule is the spoof, not the happy path. One message
wears the owner's From line and a signature that does not match. It is
dropped, and neither list changes. Another message has a real signature and
the same From line, and no second proof. It becomes a contact. `whitelist.txt`
does not gain a line. That is the whole distinction, and it is the one worth
keeping when the next shortcut suggests itself.
