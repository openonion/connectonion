# The dry run that left out the people

*2026-12-26*

Mailchimp has its own command line program, `mcapi`. It covers the whole service, and every command takes `--dry-run`. An agent that can read a help page could use it as it is, so the first question for `co mailchimp` was whether it needed to exist.

We asked `mcapi` for a dry run of sending a campaign. It answered with 20 lines of JSON. The useful two were these:

```json
"method": "POST",
"url": ".../3.0/campaigns/c000000001/actions/send"
```

That is a correct description of the request. It leaves out what a person would ask before pressing the button: which subject, to whom, and how many of them. A newsletter goes to everybody at once and cannot be called back.

So `co mailchimp send` looks those things up and prints them first:

```bash
co mailchimp send c0123abcde
```

The second rule was that a campaign needs a test email before it can go out. We searched Mailchimp's published API description for a field that says one was sent. There is none. `co` therefore writes its own note when it sends a test.

A note like that goes stale. We tested a campaign, replaced its text, and asked for the send. The old test said nothing about the new text. The note now holds a fingerprint of the content, the subject and the sender, and `send` refuses when the fingerprint no longer matches:

```
c000000002 changed after its last test email, so nothing was sent.
```

The trial ran `mcapi` against a stand-in for Mailchimp on our own computer, with an audience of 3 invented readers.

`co mailchimp` is experimental. If it miscounts an audience or refuses a campaign it should send, write to aaron@openonion.ai with the command and what it printed.
