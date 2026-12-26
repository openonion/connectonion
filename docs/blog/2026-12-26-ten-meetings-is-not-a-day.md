# Ten meetings is not a day

*2026-12-26*

We were checking every calendar command before a release, with the real CLI and a made-up Microsoft server behind it. The made-up day held sixteen half-hour meetings, back to back, from nine to five. We asked `co outlook calendar free` for an hour. It offered us 2 pm to 5 pm.

Microsoft sends calendar events ten at a time unless you ask for more, and puts the address of the next page at the bottom of the answer. We did not ask for more, and we did not read the bottom of the answer. So the tenth meeting ended at two, and as far as the command could tell, the day ended with it. `today` and `meetings` read the same first ten and said nothing about the rest.

The same command was also wrong in the other direction. A public holiday sits on a calendar all day, marked as free time. We never asked how an event was marked, so one birthday was enough to answer "No free slots".

Both came from trusting a list without asking what kind of list it was. A short answer looks exactly like a quiet day. The commands now read every page, and an event marked free, or cancelled, no longer takes up the day. This was only tried against the made-up server, not a real mailbox.
