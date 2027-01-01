# co paypal

See who paid you, send an invoice in two steps, and see which disputes wait for you, on your own PayPal account.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co paypal transactions --since 2026-12-01
co paypal invoices --status unpaid            # also: draft, paid, refunded, cancelled
co paypal invoice create --to sam@example.com --item "Design work" --amount 1200 --currency AUD --due-days 14 --yes
co paypal invoice show <invoice-id>
co paypal invoice send <invoice-id> --yes
co paypal disputes --state to-answer          # also: waiting, in-review, resolved
co paypal dispute <dispute-id>
```

`create` and `send` print a preview until you add `--yes`. Every command takes `--sandbox`, for PayPal's test server.

## Setup

In [PayPal's developer dashboard](https://developer.paypal.com/dashboard/), make an app and tick the features you need in it: Transaction search, Invoicing, Customer disputes. Then save its keys:

```bash
co env set PAYPAL_CLIENT_ID <id> --secret
co env set PAYPAL_CLIENT_SECRET <secret> --secret
```

The dashboard has a Sandbox side with its own apps and keys. Save those as `PAYPAL_SANDBOX_CLIENT_ID` and `PAYPAL_SANDBOX_CLIENT_SECRET`, and add `--sandbox`. The two never mix.

When a feature is missing, PayPal answers 403. Tick it and run the command again: `co` drops the old token, because a token keeps the permissions it was made with.

## Transactions

Money in is positive, money out is negative, so a refund is its own row with a minus. `type` is PayPal's code, such as `T0007` for a website payment or `T1107` for a refund ([all codes](https://developer.paypal.com/reports/reference/t-codes)).

PayPal reads at most 31 days at a time. For a longer time, `co` reads the first 31 days, says that this is not all, and prints the command for the rest in `next`. PayPal can be three hours behind; `complete_until` says how far it has got. Days are counted in UTC.

## An invoice in two steps

1. **`create`** makes a draft with one item. The customer gets nothing.
2. **`send`** shows primary and copy recipient counts, the total and the due date. Check the full addresses in PayPal before sending. With `--yes` PayPal emails it. The email cannot be taken back; an unpaid invoice can be cancelled on paypal.com.

If the connection breaks, run the same `create` again. For a day, it finds the draft it already made, by a private memo on the invoice, and gives you that one instead of a second. To make a second, identical invoice on purpose, add `--another 2`. `send` on an invoice that is already out sends nothing.

Not included: payouts, refunds, answering or accepting a dispute, reminders, tax, discounts and invoices with several items. Add those to the draft on paypal.com.

Sources: [Transaction search](https://developer.paypal.com/api/transaction-search/v1/search-get), PayPal's [API descriptions](https://github.com/paypal/paypal-rest-api-specifications) for invoicing and disputes, [currencies](https://developer.paypal.com/reference/currency-codes). Issue [#4254](https://github.com/openonion/connectonion/issues/4254).
