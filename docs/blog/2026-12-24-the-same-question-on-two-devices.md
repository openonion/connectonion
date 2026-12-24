# Two devices asked the same question

I sent “Check budget” from a phone just as a second device asked the same Bot the same question. The second device got an answer first. The phone cleared its pending bubble.

The phone knew the length of the conversation when I pressed Send. It looked for the same words after that point. Both devices could have started from the very same history, so both messages passed that test.

The proposed change reuses the random identifier the phone already assigns to its local receipt. The Host stores it beside the user message and returns it in conversation history. The model still receives the original question. A client with the identifier can wait for its own message even when another device gets a reply first.

A timestamp would still depend on clock agreement. A new round trip to reserve a number would delay the first send. Passing the existing identifier takes neither. It answers which message arrived. It gives no authority to send and makes no promise that repeated requests run only once.
