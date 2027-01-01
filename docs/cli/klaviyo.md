# co klaviyo

Read what your last Klaviyo mails did, and leave the next one there as a draft.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co klaviyo segments                  # your segments and their IDs, last changed first
co klaviyo report --last 5           # opens, clicks, unsubscribes and orders of the newest five
co klaviyo draft --segment Vw8TqR --subject "Back in stock" --input-file mail.html
co klaviyo draft --segment Vw8TqR --subject "Back in stock" --input-file mail.html --yes
```

## Setup

Create a private key under [Settings > API keys](https://www.klaviyo.com/settings/account/api-keys), then save it:

```bash
co env set KLAVIYO_API_KEY <key> --secret
```

| Commands | Access the key needs |
|---|---|
| `segments`, `report` | read: Campaigns, Metrics, Segments |
| `draft` | read: Accounts, Segments; full: Campaigns, Templates |

A key with only read access makes `co klaviyo` read-only.

## Writing a draft

`draft` prints a preview until you add `--yes`: the subject, the sender, the segment and how many people are in it. With `--yes` it adds a template and an unsent campaign, and prints the campaign's link. Nobody gets mail from this.

`co klaviyo` has no command that sends or schedules. Open the link, look at the mail and send it in Klaviyo.

- `--input-file` takes one HTML file. Klaviyo's own tags, such as `{{ first_name }}`, work in it.
- For the unsubscribe link, put `{% unsubscribe %}` in the mail. Klaviyo adds one at the bottom of a marketing mail that has none.
- The sender is your account's default one.
- The number of people is the whole segment. Klaviyo mails only those who agreed to receive marketing, so fewer may get it.

## Reading a report

`report` covers email campaigns of the past 365 days. Rates are fractions: 0.25 is 25%. A campaign with more than one message has one line of results for each. Orders and their value are Klaviyo's own count of what followed a mail, and are left out when the account has no Placed Order metric.

Results are totals, with no names or addresses. Klaviyo answers 2 reports a minute and 225 a day.

## Not included

Sending, scheduling, contacts, text messages, flows, and editing a draft that exists.

Issue: [#4378](https://github.com/openonion/connectonion/issues/4378). Sources: [Klaviyo's OpenAPI file](https://github.com/klaviyo/openapi), [unsubscribe links](https://help.klaviyo.com/hc/en-us/articles/115006054267).
