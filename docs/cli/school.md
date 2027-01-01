# co school

What is due at school: assignments, quizzes, exams and classes from Canvas or Moodle, for a student or for a parent.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed. Leave the calendar link out.

```bash
co school add "<calendar link>"               # once
co school due --days 7                        # soonest first
co school due --course COMP9900 --tz Australia/Sydney
co school show <id from due>                  # the teacher's text, and the link to it
co school remove                              # forget the link on this computer
```

## Setup

Both systems give each student a private calendar link. It needs no key and no approval from the school.

- **Canvas:** open Calendar, then **Calendar Feed** at the side, and copy the link.
- **Moodle:** open Calendar, then **Import or export calendars**, then **Export calendar**. Choose **All events** and **Recent and next 60 days**, then **Get calendar URL**.

**The link works like a password.** Whoever has it can read the calendar. `co school add` keeps it encrypted on this computer and no command prints it. If it got out: in Moodle, a new password makes the old link stop working. For Canvas, ask the school.

## Two schools, or two children

Give the second link a label. `due` then reads every link and marks each item with its label.

```bash
co school add "<link>" --child mia
co school due --child mia
```

For a child, use a link that the child or the school shared with you. What an agent reads goes to the model you chose for it.

## Reading the answer

- `when` is in this computer's time zone, or the one in `--tz`.
- **Canvas gives no time for homework due at 23:59**, only the date. `co school` then writes the date and `"time": "23:59, in the course's time zone"`.
- An item with `ends` lasts until then, such as an exam or a class. A Moodle quiz is two items, "opens" and "closes".
- **The calendar does not say what was handed in.** Neither system puts it there.
- A Moodle link made for "This week" holds only this week, whatever `--days` says. `due` says so when that is the case.

## Limits

No grades, no handing in, and no other school systems. Canvas's API policy does not allow access through technology that Instructure has not approved, and each school decides whether Moodle's web services are on. Canvas lists 30 days back and a year ahead.

Sources: [Moodle calendar export](https://docs.moodle.org/en/Calendar_export), [Canvas calendar feed](https://community.canvaslms.com/docs/DOC-10691), [Canvas API policy](https://www.instructure.com/policies/api-policy), and the code that writes both feeds: [Canvas](https://github.com/instructure/canvas-lms/blob/master/app/models/calendar_event.rb), [Moodle](https://github.com/moodle/moodle/blob/main/public/calendar/export_execute.php). Issue [#4292](https://github.com/openonion/connectonion/issues/4292).
