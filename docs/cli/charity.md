# co charity

Look a charity up on Australia's national register, and find registered charities near a place.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co charity check "The Smith Family"                      # is this name on the register, and since when
co charity show "28 000 030 179"                         # what the register says about one ABN
co charity search --state NSW --purpose animals          # who works there on that
co charity search --town Wollongong --purpose homeless
```

There is nothing to set up. The first command downloads the register of the regulator, the Australian Charities and Not-for-profits Commission (ACNC), from data.gov.au. It is one file of about 14 MB, kept in co's global folder and fetched again after a week. The search runs on your computer, so the names you look up are sent nowhere.

## What the answers mean

`check` puts a charity of exactly this name in `on_the_register`. Capitals, spaces, "The" and "Ltd" do not count. Without one, `similar` lists others, each with a reason in `why`: it has all these words, it is spelled nearly like this, or it has these initials. RSPCA in New South Wales is registered under its full name, so the initials matter.

- **Registered** means the regulator has it on its list. It does not mean well run. It also does not show that a message or website using the name comes from that charity, so compare the ABN and the website.
- **Not on the list** does not mean fake. It can be a foreign charity, a small group, a new one, another spelling, or one whose details are withheld.
- **Revoked** charities are not in the file. The regulator's own page, linked as `official_page`, has the history and the yearly reports.
- **Tax-deductible gifts** are not in the file either. `show` links to the page of ABN Lookup that has them.

`co` repeats what the register says and gives no score. `search` sorts by name for the same reason. Purposes, groups helped and website are what each charity told the regulator, and the address is an office.

Every answer has `register`: when data.gov.au published this copy, when it was downloaded, and its age in days. If a new copy cannot be fetched, the old one is used and a note says so.

## Not included

- **Giving money.** `co charity` has no command for it.
- **Other countries.** [England and Wales](https://register-of-charities.charitycommission.gov.uk) and the [United States](https://www.irs.gov/teos) have official search pages. We found no open interface for China's 慈善中国.
- **Volunteering.** Idealist has an interface on request. Until it may be used here, a web search does this.

Sources: [the register](https://data.gov.au/data/dataset/acnc-register), CC BY 3.0 AU, and [its notes](https://data.gov.au/data/dataset/b050b242-4487-4306-abf5-07ca073e5594/resource/8687e783-a9de-4431-a8fc-d677bc475c03/download/acnc-registered-charities-dataset-user-notes.pdf). Issue #4396.

The address shows the office town and state. You can filter by postcode locally with `--postcode`. The output omits the postcode.
