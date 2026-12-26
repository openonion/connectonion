# A "No" that was filed as approved

An agent asked a question and offered two answers, Yes and No. The owner picked No on the phone. The agent got the No and stopped. The record said:

```json
{"path": "phone", "tool": "ask_user", "decision": "approved", "outcome": "No"}
```

The phone handles two kinds of question. One is an approval: may this command run? The other is a choice between answers. The code that writes the record knew only the first kind, so anything that wasn't a refusal became "approved", a picked No included.

There was a second slip in the same line. Everywhere else the record says `done` or `declined`, and `co approvals` puts a tick beside `done` only. So each real approval from a phone was listed with a red cross.

Nothing had learned from the wrong word. The nightly rules read another line, which holds the answer itself. It was still worth fixing at once, because this record is what the owner opens to see what was done in their name.

Now a yes is `done`, a no is `declined`, and a picked choice is `done` with the answer beside it. If the question is about a password or a key, the answer is left out.
