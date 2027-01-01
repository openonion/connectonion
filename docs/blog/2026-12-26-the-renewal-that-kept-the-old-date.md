# The renewal that kept the old date

*2026-12-26*

A library book is due on Monday and nobody read the reminder. We wanted an agent to notice, and to renew the book if nobody is waiting for it. Koha is an open source library system that many libraries use, so we ran one with its sample books, lent four of them to a sample member and asked it to renew one.

```xml
<RenewLoan>
  <date_due>2026-12-28 23:59</date_due>
  <renewals>0</renewals>
  <success>1</success>
</RenewLoan>
```

Success, with zero renewals and the date it had before. An agent could tell its user that nothing happened, and renew it again. Each try uses up one of the few renewals the library allows.

The book had been renewed. The member's list showed January 4. Koha writes its answer from the copy of the loan it read before renewing, so `co library renew` ignores that date and reads the list again:

```json
{"renewed": [{"title": "The Jacobite clans of the Great Glen, 1650-1784",
              "was_due": "2026-12-23 23:59", "due": "2026-12-30 23:59"}],
 "refused": [{"title": "Opus posthumous", "why": "someone else is waiting for it"}]}
```

The second thing we found limits who can use this. Koha's newer interface has no way for a member to renew. The older one does, and it asks for no password: any computer the library has allowed can read every member's loans. We gave it card number 1 to see the error message, and got the empty list of a different member instead. Every answer now names the card holder.

A public library will rarely allow a member's computer that way. The guide says so, and shows how to read the library's emails instead.

`co library` is experimental. If your library runs Koha and this fails, write to aaron@openonion.ai.
