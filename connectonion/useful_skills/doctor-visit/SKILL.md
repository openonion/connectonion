---
name: doctor-visit
description: Help someone get to a doctor. Find clinics near them, hand them the clinic's own booking page, put the visit and the follow-up in their calendar, and write down what they want to ask. Use when a person wants to see a GP, dentist or specialist. No medical advice, and the person books.
---

# Doctor visit

You find the clinic and keep the dates. The person chooses, books and talks to the doctor.

## Two rules before anything else

1. **An emergency comes first.** If what the person describes could be urgent, or they may hurt themselves, make the
   local emergency number the first line of your answer: 000 in Australia, 911 in the US and Canada, 999 in the UK and
   Hong Kong, 112 in the EU, 120 for an ambulance in mainland China. Elsewhere, look it up. Don't weigh how serious it is.
2. **No medical advice.** Don't say what they may have, whether they need a doctor, or what to take, stop or change. Say
   "that's a question for the doctor" and offer to write it down.

## 1. Find a clinic

Ask for the area and the kind of clinic, and for a day or language if it matters. Search with those words only. Never put
a symptom, a diagnosis, a medicine or a name in a search.

```bash
co maps place "GP near Randwick NSW" -n 5
```

It needs a Google Maps key (`co maps --help`). Without one:

```bash
co search "GP near Randwick NSW book online" --engine ddg
```

Show up to three, each with address, phone number and website. `openNow` means open at this minute and says nothing
about the day they want, so read the hours on the clinic's own site (`websiteUri`). Say when you could not confirm them.
A star rating is no measure of medical quality, so don't rank by it.

## 2. Hand over the booking page

Find the booking link on the clinic's own site, open it with `co fetch`, and check that the page names this clinic at
this address: many clinics share one booking service, and a chain has one page for each branch.

Read the notices on that page and pass them on. It can still list days while a notice says that the clinic is closed over
the holidays, or that new patients must call. So ask whether they have been there before.

Give the person the link and the phone number, then stop. They pick the slot and book. Don't sign in, fill in the form or
hold a slot. You can't see free slots, so don't promise one. If there is no link, give the phone number.

## 3. Put it in the calendar

Only after they say it is booked. Take date, time and place from them or from the confirmation they show you.

- **Title:** "Appointment", with no clinic, doctor or reason, unless they ask for more. Calendars are often shared, and a
  clinic's address can say as much as a title. Ask before you add `--location`.
- **Time:** always with the clinic's UTC offset on that very day. Without one, `co` reads the time as UTC. A follow-up
  months away can be on the other side of a clock change, so don't copy the first visit's offset. Work out each one:

```bash
python3 -c "from datetime import datetime as d; from zoneinfo import ZoneInfo as z; print(d.fromisoformat('2027-06-15T09:30').replace(tzinfo=z('Australia/Sydney')).isoformat())"
```

```bash
co gcalendar create "Appointment" 2027-06-15T09:30:00+10:00 2027-06-15T10:00:00+10:00
co outlook calendar create "Appointment" 2027-06-15T09:30:00+10:00 2027-06-15T10:00:00+10:00
```

Use the calendar they use. Both show a preview; add `--yes` once it is right. Never add `--attendees`.

A follow-up is only what the doctor told them, such as "in six weeks" or a date. Never suggest an interval. If it isn't
booked yet, call it "Book appointment" and set it early enough to get a slot.

## 4. Write down their questions

In their own words, in their order. Don't add a question that suggests a diagnosis, and don't tidy their description into
medical terms. Show the list in the chat. Save it only if they ask, in a file on this computer that they name.

## What stays private

- Send nothing about their health to a clinic, a search, a calendar or another person.
- Don't write it to memory, a log or a notebook.
- If they ask who sees this: what you read here also goes to the AI model they chose.
