# The draft that was already open

*2026-12-26*

Running a meetup means typing the same title, time and address into two or three websites. We wanted one file that an agent could send to all of them, with a safe stop before anything is public.

Eventbrite has a word for that stop: a new event is a draft, and only the account sees it. Luma has three kinds of event, public, members-only and private. We chose private and first called it a draft too. Then we read what it does. A private Luma event is a finished page that anyone with the link can open and register on. So `co luma create` calls it unlisted, and its preview says what a stranger with the link can do.

The second thing was in one paragraph of Luma's reference. An event created with a team calendar's key has no host, and Luma sends its "someone registered" mail to hosts. Forty people could sign up while the organiser waits for the first mail. The answer to `create` now says so.

```bash
co luma create --input-file event.yaml --yes
co eventbrite create --input-file event.yaml --yes
```

To check Eventbrite's side we ran Eventbrite's own Ruby client and `co` against the same local server. The venue, the event and the ticket arrived with the same wrapping and the same field names from both.

The file holds local time and a time zone. Written as 02:30 in Sydney on 3 October 2027, a start does not exist, because the clocks jump from two to three. `co` refuses it and says why.

Meetup is missing. Its API needs a paid Pro subscription and an approval.

Both commands are experimental. If an event comes out wrong, write to aaron@openonion.ai with the file and what you saw.
