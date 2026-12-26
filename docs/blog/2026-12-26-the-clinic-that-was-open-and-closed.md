# The clinic that was open and closed

*2026-12-26*

"Find me a doctor" sounds like a job for one search. We wanted an agent to find a clinic, hand over its booking page and remember the follow-up. The booking services we looked at offer outside developers no open way to read free slots, so the person picks the time and books.

We wrote that as a skill, a page of instructions for the agent, and followed it by hand for a family clinic in Randwick, Sydney. The booking page listed days from 26 to 29 December for one doctor. A notice on the same page said the clinic was closed from 24 December until 6 January. Another said that new patients can book only by phone.

An agent that passes on just the link sends a new patient to a form that isn't meant for them. So `doctor-visit` now tells the agent to read the notices, pass them on, and ask whether the person has been there before.

The follow-up had a trap of its own. Sydney is 11 hours ahead of UTC in January and 10 in June. Copy the offset of the first visit onto a follow-up six months later and the reminder is an hour early. The skill works out the offset for each day.

Calendars are often shared, so the entry says "Appointment" and nothing more. Searches name the kind of clinic and the area, never a symptom. The skill gives no medical advice, and it answers an emergency with the emergency number.

```bash
co copy doctor-visit
```

It is experimental. If it sends you to the wrong page, write to aaron@openonion.ai, and leave out why you needed the doctor.
