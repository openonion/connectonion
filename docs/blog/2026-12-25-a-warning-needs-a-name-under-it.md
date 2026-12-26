# A warning needs a name under it

Every experimental command in `co` opened its help with the same sentence: not yet tested against a real account; report problems at this link.

It was meant to be honest, and it had two faults. The first is that a sentence like that goes stale. Someone tries one of those commands with a real account, it works, and nobody remembers to edit the help. From then on the warning is wrong, and there were about forty copies of it. Yet a command that passed with one person's account can still fail with the next person's, whose organisation has different settings. So the sentence did not tell you whether it would work for you, before or after somebody tested it.

The second fault is what it asked of a reader. It gave them a reason to doubt and then a form to fill in.

The label stays: these commands are new, and "Experimental" says so. What follows it now is an address, aaron@openonion.ai, which belongs to the person who can fix the problem. The GitHub link is still there for people who prefer to report in the open.

We changed it in the help, in the guides and in the index that coding agents read. A test checks that every experimental command names the address, and that none of them brings the old sentence back.
