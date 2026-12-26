# The refund inside the number

*2026-12-26*

An agent could spot the same charge twice or a subscription that got more expensive. It should not need a bank password for that, so `co bank` starts from a file you download yourself.

Many banks export OFX, a standard. CSV is where the work was: we tried 34 sample files from open source bookkeeping projects. To know whether we read them right, we looked for one that states its own totals. A JD bill in double-entry-generator does: 16 payments out, 1648.43 yuan.

Our first reading found 12 payments and 1045.13. The four missing rows had amounts such as `131.77(已退款89.84)`. That is a price with the part refunded so far written inside the same cell. Subtracting it gave 16 payments and 1648.43, to the cent.

Some things no reading can settle. `05/06/2026` is a day in June or in May. An amount without a minus is a deposit in one bank's file and a purchase in another's. `co bank import` looks at the whole file first, because a single `13/06/2026` settles the order for every row. When nothing settles it, the command saves nothing and lists every open question in one answer.

```bash
co bank import december.csv --account "everyday" --currency AUD
co bank check
```

OFX brought a different surprise. Each payment carries an id, which should make a second import easy to recognise. One sample bank file numbers its only payment `1`. If a bank starts from 1 again next month, trusting that id would drop real payments without a word. So `co bank` compares the date and the amount as well.

`co bank` is experimental. If a file is read wrongly, write to aaron@openonion.ai with the column names and what was printed, and leave out your payments.
