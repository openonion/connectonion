# Declining a question without giving an answer

A phone asks which account to use. Typing "deny" gives the agent an
answer it might try as an account name. Closing the app leaves the
question open. The phone needs a separate way to say the owner declined.

In this draft, Don't allow sends a decision without any draft text.
The Host checks that the question is still open and records the refusal
in the approval journal. The next question can still receive an answer.

We tested the distinction on Linux with simulated phone messages. The
tests keep a typed "deny" as an answer. Pairing and declining on an
iPhone still need a device check.
