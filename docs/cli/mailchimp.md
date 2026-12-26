# co mailchimp

Draft a Mailchimp campaign, look at it in your own inbox, send it, and read how it did.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co mailchimp audiences                       # your lists, with the number of people in each
co mailchimp campaigns --status save         # drafts; leave --status out for every campaign
co mailchimp draft --audience a1b2c3d4e5 --subject "January news" --input-file news.html --yes
co mailchimp test c0123abcde you@example.com --yes
co mailchimp send c0123abcde                 # subject, audience and number of people; sends nothing
co mailchimp send c0123abcde --yes           # sends it to all of them
co mailchimp report c0123abcde               # opens, clicks, bounces, unsubscribes
```

## Setup

1. Install [`mcapi`](https://github.com/mailchimp/mailchimp-marketing-cli#installation), Mailchimp's own command line program.
2. Create an API key in your Mailchimp account and save it:

```bash
co env set MCAPI_TOKEN <key> --secret
```

`co` calls `mcapi` for every step. A login that you made with `mcapi auth login` works too.

## Before anything is sent

`draft`, `test` and `send` print a preview until you add `--yes`. The preview of `send` holds the subject, the sender, the audience and how many people get the mail.

A campaign goes out at once and cannot be called back, so `send` refuses one that:

- had no test email from `co mailchimp test`
- was changed after its test: the content, the subject, the preview text or the sender
- is not ready according to Mailchimp's own checklist; its reasons are printed
- is already sent or scheduled, or is an RSS or A/B campaign

Mailchimp does not tell which campaigns had a test email. `co` keeps its own note in `~/.co/mailchimp-tests.json`, so a test sent from the Mailchimp website or another computer does not count. Test again with `co mailchimp test`.

If the connection breaks during a send, `co` does not try again. Check `co mailchimp campaigns` first.

## The mail

`--input-file` takes one HTML file. The sender's name and address are the audience's default ones; change them in Mailchimp. Look for the unsubscribe link and your postal address in the test email.

## Reading a report

`open_rate` and `click_rate` are fractions: 0.25 is 25%. Some mail programs open every mail by themselves. Where Mailchimp gives a `proxy_excluded` number, it leaves those out. Reports hold totals and no names.

## Not included

Importing contacts, segments, templates, schedules, A/B tests and SMS. `mcapi` itself can do these.

Issue: [#4207](https://github.com/openonion/connectonion/issues/4207). Sources: [mcapi](https://mailchimp.com/developer/marketing/build/start-developing/cli), [send campaign](https://mailchimp.com/developer/marketing/api/campaigns/send-campaign/), [Mailchimp's API description](https://github.com/mailchimp/mailchimp-client-lib-codegen).
