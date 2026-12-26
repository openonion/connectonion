# Four months that came back as one

*2026-12-26*

An agent that keeps somebody's books will ask PayPal what came in since September. PayPal answers for at most 31 days at a time, and its documentation says so.

PayPal also publishes a [toolkit for agents](https://www.npmjs.com/package/@paypal/agent-toolkit). We ran version 1.11.0 against a server on our own machine and asked for 1 September to 26 December. The request that arrived started on 25 November. When the range is too long, the toolkit moves the start and keeps the last 31 days. Nothing in its answer mentions it, so nearly three months of income would be missing from a sum that looks complete.

`co paypal transactions` reads forward from the day you name. It prints the days it covered, says that this is not all of them, and gives the command for the rest:

```json
{"from": "2026-09-01", "to": "2026-10-01", "...": "...",
 "next": "co paypal transactions --limit 100 --since 2026-10-02",
 "note": "These are not all of them: next has more."}
```

Invoices take two steps. `create` makes a draft and `send` emails it. We checked every request and every answer against the API description PayPal publishes, then cut the line right after a draft was made. The command failed, with the draft sitting in the account. PayPal's description of invoicing has no way to mark a request as a repeat. It does have a private memo that can be searched. So `create` writes a short code there, worked out from what was typed, and looks for it first. The same command, run again, gave back the draft it had already made.

There is no refund, payout or dispute answer in it. `co paypal` is experimental. If it gets something wrong, write to aaron@openonion.ai with the command and what it printed, without your keys.
