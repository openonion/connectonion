# co expensify

Send a receipt to Expensify and see the expenses on your reports.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co expensify add ./taxi.jpg --date 2026-12-20 --amount 42.50 --currency AUD --note "Client visit"         # a preview
co expensify add ./taxi.jpg --date 2026-12-20 --amount 42.50 --currency AUD --note "Client visit" --yes
co expensify list --since 2026-12-01
```

## Setup

- **`add`** mails the picture from your Gmail. Sign in with `co auth google`. The address has to be one that Expensify knows as yours.
- **`list`** needs a key. Make one at [expensify.com/tools/integrations](https://www.expensify.com/tools/integrations), then:

```bash
co env set EXPENSIFY_USER_ID <partnerUserID>
co env set EXPENSIFY_USER_SECRET <partnerUserSecret> --secret
```

With another mailbox, send the picture to `receipts@expensify.com` yourself, for example with `co outlook send receipts@expensify.com "Receipt" "" --attach taxi.jpg`.

## Sending a receipt

`add` mails the picture to `receipts@expensify.com`. Expensify reads the shop, date and amount from it and makes the expense, with the picture attached.

`--date`, `--amount` and `--currency` are what the agent read. They are used to look for the same receipt, and to compare with `list` later. Leave out what is unclear. The preview then lists it, and the agent should ask for a better photo instead of guessing.

`--note` cannot be mailed, because Expensify ignores the text of a mail. The answer tells the user to type it in.

JPG, PNG, GIF, TIFF and PDF up to 18 MB work. An iPhone's HEIC photo has to be saved as a JPG first.

## The same receipt twice

`add` stops when this computer has mailed the same file before. With a key it also looks for an expense on the same day with the same amount, which is Expensify's own rule for a duplicate. `--again` sends it anyway.

## What the user does

`co expensify` never submits, approves or pays a report. The user looks at the report in Expensify and submits it.

## Limits

- `list` shows expenses that are on a report. One that is on no report yet may be missing.
- `list` goes back a year at most.
- A changed amount shows as the corrected one.

Sources: [create an expense](https://help.expensify.com/articles/new-expensify/reports-and-expenses/Create-an-Expense), [mailing receipts](https://community.expensify.com/discussion/2714/deep-dive-where-to-email-receipts-to-get-them-into-your-expensify-expenses), [integration server](https://integrations.expensify.com/Integration-Server/doc/). Issue [#4383](https://github.com/openonion/connectonion/issues/4383).
