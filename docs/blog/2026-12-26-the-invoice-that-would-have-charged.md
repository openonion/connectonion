# The invoice that would have charged a card

*2026-12-26*

`co stripe` could read customers, invoices and subscriptions. Someone who works alone also wants to see who paid, and to bill a client. So we added `co stripe payments` and an invoice in two steps: `create` makes a draft, and `send` emails it.

Stripe publishes [stripe-mock](https://github.com/stripe/stripe-mock), a small server that checks each request against its API description and answers with sample data. We asked it for an invoice and tried to send that one. Our command refused:

```
Invoice in_1 cannot be sent: it charges the customer's saved card instead of asking them to pay.
```

The sample invoice had `collection_method: charge_automatically`, and that is Stripe's default. An invoice made without naming a method tries the customer's saved card once it is final. `create` always sets the other method, `send_invoice`, and `send` checks it again, because an agent can be handed the ID of any invoice in the account.

stripe-mock forgets everything between requests, so we put a small server in front of it that remembers, and then broke the connection. Making an invoice takes two requests, one for the draft and one for its item, and we cut the second. Every request carries a key worked out from what was typed. Stripe keeps such a key for at least a day and answers a repeat with the first result. The same command, run again, put the missing item on the draft it had already made. Run a third time it reports that nothing new was made.

Stripe counts in the smallest unit of a currency, so 120000 means 1200.00 Australian dollars or 120000 yen. The new commands print the amount with its currency, and refuse 12.5 yen.

Refunds and charges stay out. `co stripe` is experimental. If it gets something wrong, write to aaron@openonion.ai with the command and what it printed, without your key.
