# A holiday has no hour

*2026-12-26*

`co gcalendar list` showed a public holiday as "2026-12-28 12:00 AM UTC: Holiday". Google had said nothing about midnight, and nothing about UTC. It had sent a date, because an all-day event is a date. Our code only knew how to print times, so it read the date as the first minute of the day and added a zone.

An agent takes such a line at its word. In Sydney, midnight UTC is eleven in the morning, so "am I free at nine on the 28th" gets a yes.

With Google the fix is one check, because a date looks different from a time. Outlook was the harder half. Microsoft always sends a time, and says beside it that the event takes the whole day. As far as we know, that midnight comes in two forms: midnight in UTC, or midnight where the event was made. A Sydney holiday then starts at one in the afternoon the day before. We did not want to guess the zone, so we add thirteen hours and read off the date. That lands on the right day for any zone from Hawaii to Auckland.

Both commands now print "2026-12-28 (all day)". `read` also shows the end, which calendars store as the day after, so it says "2026-12-29 (not included)". This was tried with made-up events, not on a real account.
