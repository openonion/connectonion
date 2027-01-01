# Paper mail: what must I do, and by when?

Result: one sentence such as "Pay the water bill by Friday 8 January", and a reminder if the person wants it.

## Ask first

Nothing. Look at the photo. Ask for another photo when a date, an amount or the end of the letter cannot be read, and say which part.

## Steps

1. Read the whole letter, small print and back side included. Find who sent it, what they want, by when, how much, and what happens after the date.
2. Find the date that counts:
   - A day is written: take that one. 03/04 may be March or April, so use the sender's country, and ask if that leaves a doubt.
   - "Within 14 days of the date of this letter": count from the date on the letter. "Within 14 days of receipt": ask when it arrived.
   - It falls on a weekend or a holiday: give the working day before.
   - It has passed: say so first.
   - There are two, such as pay by one and object by another: name both. The reminder takes the earlier.
3. Tell the person: the one sentence, then sender, amount, and what happens if they do nothing. Then anything odd.
4. Offer the reminder. After a yes, use the list they already use:

   ```bash
   co gtasks create "Pay the water bill (86.40 EUR)" --due 2027-01-08 --notes "Letter of 18 Dec from the water company" --yes
   co todoist create "Pay the water bill (86.40 EUR) by 8 January" --yes
   ```

   Google Tasks shows a day and no hour. For something with an hour, or to be warned days ahead, use the calendar. Give the hour with the person's own UTC offset, because a time without one is read as UTC:

   ```bash
   co gcalendar create "Letter: water bill is due Friday" 2027-01-05T09:00:00+01:00 2027-01-05T09:15:00+01:00 --yes
   ```

## Money and pressure

Never pay from a letter, and never copy its bank details into a payment, a task or a mail. Say this whenever a letter asks for money: check the account with the sender, by a phone number from an earlier letter or from their own site, not from this one.

Say plainly when a letter looks wrong: a new bank account, a QR code to pay at once, a threat with hours to act, a sender who does not know the person's name.

## Never

Do not answer, sign, object or pay. Do not give legal or medical advice: name the date and who to ask. Do not keep the photo or its text anywhere, and put no ID, customer or account number into the reminder.
