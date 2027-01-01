# co bank and co up

Read bank statements: a file you downloaded from any bank, or your own account at Up in Australia.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed. Leave out your payments.

```bash
co bank import statement.ofx                              # OFX or QFX: the file names its own accounts
co bank import december.csv --account "everyday" --currency AUD
co bank list --from 2026-12-01 --search "coffee"
co bank summary --month 2026-12                           # totals only
co bank check                                             # double charges, subscriptions, outliers
co bank forget --yes                                      # delete what was imported
```

## Setup

There is no sign-in and no key. You download a statement from your bank's own site, as OFX or QFX if it offers one and as CSV if not, and give the agent the file. The agent never needs a bank password or a one-time code.

## Where it goes

- `import` keeps the transactions in `bank.json` in `co`'s global folder (`~/.co`), readable only by you (mode 0600 on macOS and Linux). It is not encrypted. `co bank forget --yes` deletes it.
- Whatever a command prints goes to the model you chose. `list` and `check` print single payments, and `import` prints the first three so the reading can be checked. `summary` prints totals by account and month, without descriptions.
- An account number is shown and kept as its last four digits. Long numbers inside a description are shortened the same way.
- No command moves money, pays a bill or changes an account.

## What the file does not say

OFX is a standard, so `import` needs no options. CSV differs by bank. `import` knows the column names many banks use in English, German and Chinese, and passes over the lines that Alipay (支付宝), WeChat Pay (微信), JD and Meituan write above the table. The answer shows which column was read as what.

What cannot be known from the file is asked for, all at once, and nothing is saved until it is answered:

| Option | When |
|---|---|
| `--account NAME` | always for CSV; use the same name every time |
| `--currency AUD` | no column has the currency |
| `--date-order dmy` or `mdy` | every date fits both, such as 05/06/2026 |
| `--decimal .` or `,` | 1.234 could be a thousand or one and a bit |
| `--positive in` or `out` | no amount has a minus and no column says in or out |
| `--column date=1` | a column was not recognised; by name or by number, repeated for each |

`--preview` shows how the file is read and saves nothing.

## Checking the import

- `totals`: money in, money out and net for each currency. Compare them with the statement. Amounts are exact decimal text.
- `balance_fits`: when the file has a balance column, how many balances follow from the one before. All of them means that signs and decimal marks were read correctly.
- `not_imported`: lines without a readable date and amount, such as a sum at the bottom.
- `neither_in_nor_out`: rows the file marks 不计收支 or `/`, such as money moved into a savings product. They are left out. Alipay and JD also mark some refunds this way.

Many credit card CSV files write a purchase without a minus. If purchases show up as money in, run `co bank forget --account NAME --yes` and import again with `--positive out`.

## The same payment twice

Importing a file again adds nothing, and a file that overlaps an earlier one adds only what is new. CSV has no payment ids, so equal rows are counted: two equal coffees on one day are two payments, in every file that lists them.

One account imported as OFX and also as CSV is counted twice. Use one format for each account.

## What check looks for

- `charged_twice`: the same payee and amount again within three days.
- `repeating`: payments every week, month or year, with the old price when it changed. `new` means that nothing like it appears in the first weeks of the statements.
- `stand_out`: more than three times what is usual for that payee, after at least five payments.

It lists what it sees. Whether a charge is wrong, or worth keeping, is yours to say. There is no investment, tax or credit advice.

Not included: PDF and Excel statements, dates without a year, investment accounts, categories, and open banking services, which are for accredited organisations.

## Up

[Up](https://up.com.au) is an Australian bank that gives its customers a personal access token. Make one in the Up app under Data Sharing, then:

```bash
co env set UP_TOKEN <token> --secret
co up accounts                                   # accounts and balances
co up transactions --since 2026-12-01 -n 20      # newest first
co up transactions --next "<links.next>"         # the page after that
```

Up's answer is printed unchanged. Its API has no way to make a payment. Up allows personal use only and says never to share the token with anyone. `co` sends it to Up's own address and nowhere else.

Issue [#4327](https://github.com/openonion/connectonion/issues/4327). Sources: [Up API](https://developer.up.com.au), [Up acceptable use policy](https://up.com.au/api-acceptable-use-policy/).
