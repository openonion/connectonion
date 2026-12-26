# co luma, co eventbrite

Create an event from one file on Luma, on Eventbrite or on both, and see who is coming.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co luma create --input-file event.yaml            # shows the event as a guest will read it
co luma create --input-file event.yaml --yes      # a page that opens only with its link
co luma publish evt-abc123 --yes                  # listed for everyone
co luma guests evt-abc123                         # who registered, was invited or declined

co eventbrite create --input-file event.yaml --yes   # a draft only you see
co eventbrite publish 1234567890 --yes               # public, with tickets
co eventbrite guests 1234567890                      # who took a ticket
```

Every command that creates or publishes prints a preview until you add `--yes`.

## The event file

```yaml
title: Agents meetup
start: 2027-02-10 18:30
end: 2027-02-10 21:00
timezone: Australia/Sydney
place: 1 Example St, Sydney      # or link: https://... for an online event
capacity: 60                     # Eventbrite needs it
currency: AUD                    # Eventbrite needs it, for a free event too
text: |
  Three short talks, then questions.
```

Times are local to `timezone`. The preview writes them out with the weekday and the offset, for example `Wednesday 10 February 2027, 18:30 to 21:00 (Australia/Sydney, UTC+11:00)`. A time that the clocks skip, an end before the start and a start in the past are refused.

A `link` goes to Luma as the join link. On Eventbrite it is left out, because a stranger could read it on the page; add it on the website for people with a ticket.

Luma reads `text` as Markdown. Eventbrite gets it as plain paragraphs.

## Setup

**Luma** gives an API key to calendars with a Luma Plus subscription. Create it at `luma.com/calendar/manage/api-keys`. It belongs to one calendar and can do everything there.

```bash
co env set LUMA_API_KEY <key> --secret
```

**Eventbrite** gives every account a private token, on the page `eventbrite.com/platform/api-keys`.

```bash
co env set EVENTBRITE_TOKEN <token> --secret
```

If the token sees more than one organization, `create` lists them and asks for `--organization <id>`.

## The ID of an event made on the website

- Luma: the `evt-...` in the address of the event's manage page.
- Eventbrite: the number at the end of the event's address.

## What to know

- Luma has no drafts. `create` makes an event that is not listed, but whoever has the link can register.
- An event made with the key of a Luma team calendar has no host, so Luma tells nobody about new guests. Add a host on the website, or read `guests`.
- Running `create` twice makes two events.
- Tickets are free ones. Set prices on the website while the event is still a draft or unlisted.
- `guests` reads all pages, up to 40, and says when there are more. It leaves out phone numbers, check-in codes and answers to questions.
- Cancelling, changing an event and writing to guests are done on the websites. Cancelling on Luma deletes the event and tells every guest.

## Not included

- **Meetup.** Its API is only for Meetup Pro subscribers, and Meetup approves each application.
- **Luma's server for chat apps** (`mcp.luma.com`), which needs no subscription. It accepts only programs whose maker publishes a sign-in document (OAuth Client ID Metadata Document) on the web. `co` has none yet.

Sources: [Luma's API](https://docs.luma.com/reference/getting-started-with-your-api.md), [Luma's MCP server](https://help.luma.com/p/mcp), [Eventbrite's API](https://www.eventbrite.com/platform/api), [Eventbrite's Ruby client](https://github.com/eventbrite/eventbrite-sdk-ruby), [Meetup's API access](https://help.meetup.com/hc/en-us/articles/41453576628749). Issue [#4265](https://github.com/openonion/connectonion/issues/4265).
