# The report that could only be asked twice

*2026-12-26*

A small shop wants to know how its last five mails did before it writes the next one. The first plan for `co klaviyo report` was the obvious loop: list five campaigns, ask for the results of each.

Klaviyo publishes a file that describes its whole API. The entry for campaign results has three details that ended the plan:

- It may be asked 2 times a minute, and 225 times a day. A loop over five campaigns stops at the third.
- It wants the ID of a "conversion metric" in every question, even when you only care about opens.
- Its answer holds campaign IDs and numbers. There are no names and no dates in it.

So the command asks for results once, for a whole year of email campaigns, and matches the IDs against the campaign list afterwards. Five campaigns or fifty cost the same single question.

For the conversion metric it looks for one called Placed Order, which turns the answer into orders and money. An account without it still gets its opens and clicks, and the output says why the orders are missing.

```bash
co klaviyo report --last 5
```

Writing a mail went the other way and got shorter. In the newest version of the API, a campaign can name its template, its segment and its subject in one request. `co klaviyo draft` stores the HTML, makes the campaign, and prints the link where a person can look at it and press send. There is no command here that sends. One of the tests reads the source file and fails if the address for sending ever appears in it.

We tried all of this against a stand-in that checks each request with Klaviyo's published file. It accepted the draft on the first try.

`co klaviyo` is experimental. If a number differs from the one Klaviyo shows you, write to aaron@openonion.ai with both.
