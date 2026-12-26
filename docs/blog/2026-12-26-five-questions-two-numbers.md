# Five questions, two numbers

*2026-12-26*

An agent can agree on a meeting by email and then stop at a Calendly page, because the page wants a person to click. Calendly has an API that books directly, so `co calendly` lists the free times and books one.

The booking itself is one request. The trouble sits in what the host asks first. A meeting type can carry questions, and each answer has to be sent back with the question's `position`. We were going to use that number on the command line: `--answer 2="Acme"`.

Then we read the example in Calendly's own reference. It has five questions, and their positions are only ever 0 or 2. An agent that answered question 2 would have been answering several at once.

So `co calendly types` numbers the questions itself, from 1, and leaves out the ones the host switched off. Calendly still gets its own position back.

```bash
co calendly slots <type-id> --from 2027-01-05 --to 2027-01-09
co calendly book <type-id> 2027-01-06T02:30:00Z --name "Sam" --email sam@example.com --answer 1="Acme" --yes
```

A time gets the same suspicion. `2027-01-06T10:30` could be the host's morning or the guest's, so a time without a zone is refused. Each free slot is printed in UTC, ready to copy, next to the host's local time.

Slots also vanish. `book` looks again just before it writes. When we booked 02:30 and then asked for it a second time, it answered with the three nearest free times and booked nothing.

`co calendly` is experimental. If it books the wrong time, write to aaron@openonion.ai with the command and what it printed.
