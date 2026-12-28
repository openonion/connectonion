# A company that never got its mail

REM makes a page for a company when someone's career mentions it. The page has a
name and the people who worked there. Under Domains it says Unknown.

REM also reads the mail. Alice gets receipts from `mail.eventsdesk.example`. The
notebook has a page called EventsDesk. Nothing connected the two, so the page
stayed empty while the mail sat in the archive.

On the notebook where this was reported, 74 of 98 organisation pages had no
domain. Twelve of them carried the name of a company that was sending mail, 821
messages in all.

## A second reason

Once a page is written, its lines carry citations:

```
- eventsdesk.example [1]
```

The code that maps organisations read only a bare domain with nothing after it.
Of the 23 pages with a domain, it recognised one.

## What changed

The map now reads cited domains. When a page has a name, no domain, and mail
arrives from a domain with that same name, the page gets the domain and a line
saying it has not been verified.

It does this only when one page fits one domain. Two pages with the name, or two
domains, is a question for a person. Names under four letters are left alone.

On a copy of the same notebook, 11 pages got their domain.

## Still open

A company that only sends automated mail and has no page still gets none.
