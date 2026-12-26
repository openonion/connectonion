# Did the five dollars leave?

*2026-12-26*

`co transfer` sends credits to another agent. It asks first, because a transfer cannot be undone. Once you have said yes, a request goes out, and an answer comes back with the transfer's number.

Sometimes the answer does not come back. The connection drops, or the server takes too long. `co` then printed more than a hundred lines of Python traceback. Most people read that as "it did not work", and so would an agent running the command, so the next step is to run it again. But the connection can drop after the server has moved the money and before it could say so. Running it again sends the same amount a second time.

We tried it with a small server on our own machine that reads the request, notes the amount, and hangs up. No real credits were involved. It had the whole transfer in its log, and the sender saw a crash.

Now the command says what is true: there was no answer, the transfer may already have gone through, and `co transfer list --sent` is where to look before sending again.

In the same screen we found that sending 0.001 asked "Send $0.00?". It shows the real amount now.

A program that loses an answer knows less than it did a second ago. For anything that cannot be undone, "I don't know" is the useful message.
