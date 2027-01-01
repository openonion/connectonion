# Look it up, then change it

`co hubspot`, `co zendesk` and `co confluence` could list things a hundred at a time. To find one customer an agent had to read page after page, and when it found the deal it could not change it.

```bash
co hubspot search contacts "ada@example.com"
co hubspot note contacts <contact-id> "Asked for a quote" --yes
co hubspot update deals <deal-id> --set amount=1200 --yes

co zendesk search "refund status:open"
co zendesk status <ticket-id> solved --yes

co confluence search "travel policy" --space HR
co confluence update <page-id> --input-file policy.html --version 4 --yes
```

Without `--yes` each change is only shown.

Updating a Confluence page replaces all of its text, so an agent working from an old copy could wipe out what a colleague wrote in the meantime. That is why `--version` is required. It is the number `co confluence read` gave with the text. If the page has moved on, nothing is changed and the message says to read it again.

Marking a Zendesk ticket solved can email the customer, depending on how the account is set up. The preview says so before anything happens.

We built this from the published API descriptions and tested it against stand-in answers. It has not run on real HubSpot, Zendesk or Confluence accounts yet.
