# The deck nobody made

`co anki stats "Japanese"` tells you how many cards are new, due and learned in one Anki deck. Its help says "Read-only". Type the name wrong, and Anki gains an empty deck with that wrong name.

Nothing in our command creates a deck. It asks AnkiConnect, the add-on that lets other programs talk to Anki, for the numbers of a deck. AnkiConnect turns the name into a number first, and the function it uses for that has a habit: a name it does not know gets a new deck. We read this in the add-on's published code and saw the same function make a deck in an empty test collection.

For a person this is a small mess to tidy up. For an agent it is worse. An agent that is not sure of a name tries a few, because the help says that reading is safe. Each guess leaves a deck behind, and the next `co anki decks` lists the guesses as if they were real.

So the command now asks for the list of names first. A deck that is not on it gets a plain answer, "Anki has no deck named", and the command that lists the real ones. Upper and lower case do not matter, as in Anki.

The label on our command was only as true as the label on the thing behind it. This was tried against a stand-in for the add-on, not in a running Anki.
