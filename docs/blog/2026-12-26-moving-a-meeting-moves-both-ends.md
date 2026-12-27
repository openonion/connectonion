# Moving a meeting moves both ends

*2026-12-26*

Drag a meeting in any calendar app and the whole block moves. `co gcalendar update <id> --start` did not work like that. We had a one-hour call at ten and told the command to start it at three. It sent Google the new start and the old end: a meeting from three to eleven, four hours before it began.

The command did what its help said. "Fields you leave out stay as they are." For a title or a room that is right. For a start and an end it is not, because nobody thinks of a meeting as two unrelated moments. The thing you leave alone when you move it is how long it takes. So a new start without an end now carries the end along.

The second surprise sat in the same lines. A holiday is stored as a date. Moving one from the 28th to the 29th by typing two dates turned it into a meeting from midnight to midnight UTC, and `create` did the same with a new one. A date without a time already says what the person means, so two dates now make an all-day event, in Google and in Outlook.

Neither was reported to us. We found them by running every calendar command against a made-up server and reading what was sent, not only what was printed. The printed line said "Event updated" each time. A real account still has to try it.
