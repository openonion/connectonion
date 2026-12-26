# The day that starts at eleven

*2026-12-26*

Ask `co outlook calendar today` in Sydney at nine in the morning, and it used to list yesterday's meetings. At noon it had the right day at last, without anything before eleven. The command took "today" to be the day in UTC, and in Sydney's summer that day begins at 11 am.

`free` was stranger. It looks for gaps between nine and five, and it meant nine and five in UTC. For Sydney it offered hours from eight in the evening to four in the morning. The Outlook version printed "times in UTC" beside them, so it was not lying. It was exact about hours nobody works.

We had thought about time zones here before. Every printed time says which zone it is in, and that was a fix for an earlier mistake. But a label on the answer does not help when the question was asked about the wrong day.

Now `today` runs from midnight to midnight on the clock of the computer it runs on, also on the days when clocks change, and `free` looks at nine to five on that clock and prints its offset. On a server set to UTC nothing changes.

One surprise came along. Outlook's all-day events can arrive as midnight in UTC, so yesterday's holiday reached into the Sydney morning. Those now go by their date. All of this was tried with made-up calendars, not real accounts.
