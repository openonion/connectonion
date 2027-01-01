# Homework due at no time

*2026-12-26*

Every course has its own page, and each page has its own deadline. Canvas and Moodle also give each student one private calendar link with all of them in it. `co school` reads that link and lists what is due.

A calendar file looks simple, so we checked how each system writes it. Both are open source. We ran Moodle 5.1 with a course, an essay, a quiz and an exam, and fed the class in Canvas that writes its calendar four invented items.

The lab report was due on 28 December at 23:59. In the Canvas file it had a date and no time. Canvas treats a deadline at 23:59 as a whole-day event, and a whole-day event in a calendar file has only a date. Most homework is due at 23:59. An agent that reads a bare date as the start of the day would tell you the work is late a day early. `co school` puts the time back:

```json
{"id": "event-assignment-101", "title": "Lab report 3: 报告, final; version",
 "course": "COMP9900", "when": "2026-12-28", "time": "23:59, in the course's time zone"}
```

Moodle had its own surprise. The student chooses how far ahead the link looks when making it. The same student had five items in the next 60 days, and a link made for "This week" held one. Asking it for the next two weeks would have shown an almost empty fortnight, with no error. The choice is written in the link, so `co school due` reads it there and says that the link holds only this week.

Neither calendar knows what was handed in. The answer says that every time, so that an agent does not call finished work overdue.

`co school` is experimental. If a deadline is missing or wrong, write to aaron@openonion.ai with the item, and leave your calendar link out.
