# The task that never answered

*2026-12-25*

Grok Bot's webhook answers HTTP 200 as soon as it accepts a task. The
result shows up later, in a chat window. A script that sent the task
has nothing to read.

We looked for a "get the result" endpoint, and only Manus documents
one. Then we turned the question around. These
agents have a computer of their own. They can install `co` and tell us.

So `co grokbot send "Summarise today's open PRs"` adds three lines to
the task: install `co` if it is missing, run `co report` with this
code, and say so in the chat if a step is stopped. The code already
existed. `co handoff` uses it to match a reply to the right task and
to ignore anyone else who copied it.

One detail surprised us. Every `co` agent mails from the same domain,
`mail.openonion.ai`. A Grok routine that trusts the whole domain would
run tasks from every `co` user. Name your agent's exact address there;
`co status` prints it.
