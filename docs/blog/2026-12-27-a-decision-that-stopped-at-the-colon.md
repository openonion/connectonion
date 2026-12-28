# A decision that stopped at the colon

After a coding session REM saves up to three of the owner's decisions, in the owner's own
words. The words are checked against the message, so an invented one is refused. A real one
can still be useless: "The order is" passes the check and says nothing about the order.

The first fix carried every such quote on to the end of its clause. Tried on 754 saved
decisions from a real notebook, it changed 37 of them, and many got worse. People dictate
messages without punctuation. "Remove it, only have a bash script is enough" was already
the whole decision, and the rule added "how do you think".

So code now completes a quote in two cases only: it stops right before a colon, or in the
middle of a word. On the same 754 decisions that changes three, each a heading that had lost
what came after it. If the message uses the words twice and goes on differently, or runs on
for more than 200 characters, the quote stays as it was.

For everything else the model that picks the decisions is now asked to copy each one to the
end of its sentence or clause. Whether it does has not been measured yet.
