# Subscriptions: what do I pay every month?

Result: one table of what is charged again and again, its cost per month, and where to cancel.

## Ask first

Only what you cannot see: which mailbox, if there are several. Receipts in another mailbox will be missing.

## Steps

1. Search 13 months, so that yearly payments show up. One search each, because a subject says one of these:

   ```bash
   co gmail search "newer_than:13m subject:(receipt OR invoice OR payment)" -n 200
   co gmail search "newer_than:13m subject:(subscription OR membership OR renewal OR renews OR trial)" -n 200
   ```

   Add the words of the person's own languages, such as `收据 OR 发票 OR 续费 OR 订阅` or `Rechnung OR Abo`. In Outlook: `co outlook search receipt -n 200`, one word at a time.
2. The first line says `more available: yes`? Then you saw only the newest. Search again with `before:2026/06/01`, the date of the last mail shown.
3. Group by sender. Two or more charges at a steady distance make a subscription. So does one mail that says it renews. A single receipt is a purchase: leave it out.
4. Read the newest mail of each group for the amount, the currency, the period and the next date:

   ```bash
   co gmail read <message-id>
   ```

   A "payment failed", "cancelled" or "price change" mail newer than the last receipt changes the answer. Look for one.
5. Work out the cost per month: a year divided by 12, a week times 52 divided by 12. Add up each currency on its own.

## Answer

| Service | Charged | Per month | Last | Next | Cancel |
|---|---|---|---|---|---|
| Example Music | 11.99 EUR a month | 11.99 EUR | 3 Dec | 3 Jan | example.com, Account |

Below the table: the total per currency, trials that turn into payments with their date, prices that went up, and subscriptions you are unsure about. End with how many mails you read and which mailbox.

## Where to cancel

Name the service's own site and the menu, when a mail says it. Before you pass on a link from a mail, compare its domain with the domain that the receipts come from. When they differ, give no link and say why: a mail that says "cancel here" is a common trick.

## Never

Do not cancel, do not sign in anywhere, do not open the links, and do not answer the sender. If the person asks you to cancel, that is a new task with its own yes.
