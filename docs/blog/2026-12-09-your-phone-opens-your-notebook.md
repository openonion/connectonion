# Your phone opens your notebook

The owner opened his co rem link on a phone and got two wrong answers in a row.

First, the Host refused the phone, which is right: it had never seen that browser. But the page said "Check that co ai is still running", which was wrong, because co ai was running. The refusal didn't name the browser, and the Host's log didn't record it. Nothing told him what to do.

Then, once the phone was allowed, the page said the notebook was "too large to open here". The whole notebook travelled as one frame: 35 MB of reader data and a 17 MiB page, against a 16 MiB cap.

## A refusal names who and how

When the Host refuses a browser, it now says which one and why: `code: "not_allowed"` and the browser's address. The same line goes into the Host's log. O Chat shows the address and the two ways in:

```
co rem open --live --pair
```

That prints the live link with a one-time code in its fragment, plus a QR code to scan. Opening the link on the phone makes that browser an administrator of the Host. The code works once, for ten minutes, and the Host stores only its hash. The second way is still the manual one: `co trust admin add <address>`.

## The notebook arrives a page at a time

SQLite is the truth (#3662), and the Host already answered queries. The reader just never asked them. Now the remote page carries the first screen and every page's metadata: lists, counts and the graph. When a page opens, the reader asks the Host for its body, translations and session turns with a signed `WIKI_READ {op: "page"}`. A fixture notebook past 16 MiB boots in under 4 MB, and the reader's own code is 2.2 MB of that. The owner's own reader on his Mac still carries everything, and one loader decides between embedded and fetched.

Next, the shell and the data part ways for good: the reader's code, cached by the browser per release, and the first screen as one more query.
