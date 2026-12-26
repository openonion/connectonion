# The doctor-visit skill

Helps an agent get someone to a doctor: find clinics nearby, hand over the clinic's own booking page, put the visit and the follow-up in the calendar, and write down what the person wants to ask.

**Experimental:** if something goes wrong, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues). Leave out anything about your health.

It is a skill, a page of instructions for the agent, and not a `co` command. (`co doctor` is something else: it checks your ConnectOnion installation.)

```bash
co skills link --only doctor-visit     # for Claude Code and Codex
co copy doctor-visit                   # or a copy in this project, for co ai
```

Then ask your agent: "I need a GP near Randwick, any day after the 6th."

## What the agent does

1. **Finds clinics** with `co maps place`, which now also prints each place's phone number and website. That needs a Google Maps key. Without one it uses `co search --engine ddg`, which is free.
2. **Gives you the booking page.** You pick the time and book. It passes on what the page says about closing days and new patients.
3. **Puts it in the calendar** once you say it is booked, with `co gcalendar create` or `co outlook calendar create`. The entry is called "Appointment" and nothing more, because calendars are often shared.
4. **Writes down your questions**, in your own words.

## Limits

- **No medical advice:** nothing on what you may have, whether to see a doctor, or what to take.
- **Emergencies:** it answers with the local emergency number first.
- **It can't see free slots.** We found no open way for outside developers to read them from HotDoc, Haodf (好大夫) or WeDoctor (微医).
- **Privacy:** searches name only the kind of clinic and the area. Your questions stay in the chat, unless you ask for a file on your computer. What the agent reads also goes to the AI model you chose.

Issue: #4326.
