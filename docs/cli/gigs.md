# co gigs

New dates of the artists you like, and when their tickets go on sale. The dates come from Ticketmaster.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co gigs search "Jay Chou" --city Sydney      # shows with this name
co gigs follow "Jay Chou" --city Sydney      # follow exactly this artist
co gigs new                                  # shows that are new or changed since the last look
co gigs upcoming --days 7                    # ticket sales that open soon
co gigs unfollow "Jay Chou, Sydney"
```

## Setup

Create a free key at [developer.ticketmaster.com](https://developer.ticketmaster.com/products-and-docs/apis/getting-started/) and save it:

```bash
co env set TICKETMASTER_API_KEY <key> --secret
```

The key allows 5,000 calls a day. `new` and `upcoming` use one for each followed artist, `follow` two or three. It is your own key under [Ticketmaster's terms](https://developer.ticketmaster.com/support/terms-of-use/), which do not allow earning money with it.

To look once a day, let [`co schedule`](schedule.md) do it:

```yaml
- name: gigs
  at: "09:00"
  tz: Australia/Sydney
  run: "Run co gigs new. If it prints shows, tell me about them. Then run co gigs upcoming and put a reminder in my calendar for each sale that has none."
```

## What it prints

- `follow` needs the artist's exact name, so a tribute band is never followed by mistake. When no artist or more than one has it, the error lists names with their ids, and an id works in place of the name.
- `--city` is compared with a part of the city's name, on this computer. `other_cities` names where else the artist plays. Without `--city`, every city counts. Add `--country AU` when a city's name exists twice or an artist has more than 200 dates; `not_read` says when that happens.
- `date` and `time` are those at the show, in `time_zone`. They are null while Ticketmaster has not set them.
- Each sale has two times: `opens_at_the_show` on the clock where the show is, and `opens_here` on this computer's clock. Both are null until there is a time, and the first also when Ticketmaster gives no time zone. Presales have their own line.
- `new` prints a show once, and again when its date, time, venue or a sale time changes, or when it is cancelled, postponed or rescheduled. `was` holds the old values, sale times there in UTC.
- `upcoming` adds `remind_at`, ten minutes before the sale opens, on this computer's clock.

## What it does not do

It never buys, holds or queues for a ticket, and does not open ticket pages. Ticketmaster's terms forbid software that does, also when a person presses the last button. The answer has the link, and the user buys.

It sees only what is sold through Ticketmaster and the services in its API.

Sources: [Discovery API](https://developer.ticketmaster.com/products-and-docs/apis/discovery-api/v2/). Planned in [#4370](https://github.com/openonion/connectonion/issues/4370).
