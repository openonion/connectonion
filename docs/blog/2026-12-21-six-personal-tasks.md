# Six tasks, 785 reads

I opened my personal list. Six tasks appeared. SQLite had answered 785 queries.

We had been asking for every task in the notebook, then loading its context and history separately. Only after reconstructing every imported task did the dashboard pick out the six I could see. Checking whether a tap had already created a task took the same detour.

The first source already carries the request key. We can narrow the candidates there, load their histories and contexts in two batches, then apply the same ownership and exact key checks. Reading those batches in one transaction keeps the result consistent if another device writes at the same time.

On the same local snapshot, the personal list took three queries and less than a millisecond. The old path took about seven milliseconds. That saves work on every refresh. It also tells us to keep looking elsewhere for a long wait on a Bot reply.
