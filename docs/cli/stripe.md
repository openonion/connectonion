# co stripe

Review payments by customer ID, and send an invoice, on your own Stripe account.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co stripe payments --limit 10
co stripe customers                          # also: invoices, subscriptions
co stripe invoice create <customer-id> --item "Design work" --amount 1200.00 --currency aud --due-days 14 --yes
co stripe invoice show <invoice-id>
co stripe invoice send <invoice-id> --yes
```

`create` and `send` print a preview until you add `--yes`.

## Setup

In Stripe's Dashboard, under Developers and API keys, make a restricted key and save it:

```bash
co env set STRIPE_API_KEY <key> --secret
```

| To run | The key needs |
|---|---|
| `customers`, `invoices`, `subscriptions`, `invoice show` | Read on that resource |
| `payments` | Read on PaymentIntents and Charges |
| `invoice create` | Read on Customers, Write on Invoices |
| `invoice send` | Write on Invoices |

A read-only key keeps working for everything that reads. When a permission is missing, the error passes on Stripe's sentence, which names it. A key from a Stripe sandbox works too, and there Stripe sends no email.

## An invoice in two steps

1. **`create`** makes a draft with one item. The customer gets nothing. The draft can still be edited or deleted in the Dashboard.
2. **`send`** shows the name, email address, items, total and due date, and with `--yes` Stripe emails the invoice. From then on it is final: its amounts cannot be edited, and a wrong one can only be voided in the Dashboard. On an invoice that is already open, `send` is a reminder.

Every invoice says whether it is `live` or in a `sandbox`.

`send` refuses an invoice that charges a saved card by itself, one with nothing to pay, one that is paid or void, and one whose customer has no email address.

## Running a command twice

For about a day, the same `create` command gives you the same invoice instead of a second one, and says so. If the connection broke halfway, run it again: it finishes the draft it started. To make a second, identical invoice on purpose, add `--another 2`.

`send` works the same way, so a repeat within a day does not send a second email.

## Amounts

`payments` identifies a customer by Stripe ID when available. Guest payments can have a null `customer`. The list leaves out billing names, billing email addresses and receipt addresses. Use the payment ID in the Stripe Dashboard to check a specific payer.

`payments` and `invoice` print money as people write it, such as `1200.00 AUD` or `1200 JPY`. The lists `customers`, `invoices` and `subscriptions` are Stripe's own answer, unchanged, and count in the smallest unit: `120000` is 1200.00 AUD, and 120000 JPY.

Not included: refunds, payouts, charges, changes to subscriptions, tax and discounts, and invoices with several items (add those to the draft in the Dashboard). Stripe's own command line covers every API call.

Sources: [Invoicing API](https://docs.stripe.com/invoicing/integration), [currencies](https://docs.stripe.com/currencies), [repeated requests](https://docs.stripe.com/api/idempotent_requests). Issue [#4210](https://github.com/openonion/connectonion/issues/4210).
