# Two devices asked the same question

I sent “Check budget” from a phone just as a second device asked the same Bot the same question. The second device got an answer first. The phone cleared its pending bubble.

The phone knew the length of the conversation when I pressed Send. It looked for the same words after that point. Both devices could have started from the very same history, so both messages passed that test.

The proposed change reuses the random identifier the phone already assigns to its local receipt. The Host stores it beside the user message and returns it in conversation history. The model still receives the original question. A client with the identifier can wait for its own message even when another device gets a reply first.

A timestamp would still depend on clock agreement. A new round trip to reserve a number would delay the first send. Passing the existing identifier takes neither. It answers which message arrived. It gives no authority to send and makes no promise that repeated requests run only once.

## When the receipt gets lost

I cut the socket right after the Host accepted a question. The Swift client connected again and read an empty conversation 18 times while the manager consulted another Bot. Both rows appeared together at the end.

The Host can already see the question during the run. It now returns a temporary user row with the same identifier and display text that history will store. This matters for a client that asks for changes since its last read. When the row stays identical, the client can append just the answer.

On the next run the first read found the question. All 17 reads during the wait showed it once. The final read showed the question and the answer. This tested a dropped connection on localhost. A Host restart would also discard the temporary row.
