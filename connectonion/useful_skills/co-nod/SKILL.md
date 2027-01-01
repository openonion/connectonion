---
name: co-nod
description: Ask the user a yes or no question in their AirPods with `co nod`, and take a nod or a shake of the head as the answer. Use when the user's hands or eyes are busy, such as cooking, or when they ask you to check with them out loud.
---

# A question answered with the head

`co nod ask "<question>"` says the question in the user's ear and prints one word: `yes`, `no` or `unclear`.
`co nod --help` has the setup. Experimental, macOS only.

## Put the question so that a nod is enough

- One question at a time, short, that yes or no answers. Never "Send it or wait?"
- Say who and what: "Send the invoice for 400 dollars to Maya Chen?", not "Send it?" The user cannot see the screen.
- Ask in the language you speak with the user.

## Read the word

- The exit code is 0 for all three words. Never write `co nod ask ... && <the action>`.
- `yes` answers this question only, not the next one.
- `unclear` means that nobody has answered. Do nothing yet, and ask once more. After a second `unclear`, ask in the chat.
- An error means that the question was not asked. Its last sentence names what to run next.

## When a nod is not enough

A head can move for another reason, and someone else can wear the AirPods. For something that cannot be undone or that
costs money, read back who and what, and ask for a typed yes in the chat.
