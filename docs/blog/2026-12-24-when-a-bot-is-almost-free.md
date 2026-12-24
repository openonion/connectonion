# The code Bot was busy for another second

I asked the manager to check a calculation with the code Bot. The previous question was almost done. The manager saw a busy session, saved that outcome and gave up. Asking again in the same turn returned the same receipt.

We could have put the second question into the running conversation. That would mix the manager’s request with a turn that might be waiting for my approval. A durable queue would need its own cancellation rules and a place to deliver answers after the manager leaves.

The Host already knows when the code Bot becomes free. It can spend up to eight seconds of the original reply budget waiting for that change. The question stays with the manager during the wait. If I stop the manager or withdraw access before dispatch, nothing goes to the code Bot.

In a browser check we held the previous session open for another second and a half. The code Bot started about a tenth of a second after release. The existing approval was still there when the manager returned the answer.
