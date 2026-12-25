# Transcripts, asked for on their own

Aaron wanted Teams meeting transcripts straight from the command line: the meeting ends, the transcript comes down, and an agent writes the summary. `co teams-meeting` already had the commands. None of them could work.

The first reason was a permission. Reading a transcript as yourself takes `OnlineMeetingTranscript.Read.All`, and Microsoft makes an administrator approve it. Microsoft's consent screen is all or nothing, so putting that one permission into `co auth microsoft` would have failed the whole sign-in for most work accounts, mail and calendar included. We had left it out on purpose, and that was right. But leaving it out with no other way in meant nobody could have it.

So it's now a step of its own: `co auth microsoft --transcripts`. It asks Microsoft for that one permission and nothing else. Microsoft's consent is incremental, so it adds to what the account already approved, and the next refresh returns everything together. The ordinary sign-in asks for exactly what it asked for before. An administrator gets a link that approves transcripts alone, so the standard link never grows without anyone noticing.

The part we were most careful about is failure. The new approval comes back with a token that can read transcripts and nothing else. Save that, and Outlook would find a token without mail. So nothing is saved until the new approval has been swapped for a token that covers everything, and a refusal, a different account or a failed swap leaves the old sign-in untouched.

The second reason was quieter. `co teams-meeting recent` called Graph's getAllTranscripts, which turns out to accept only an application's token, never a signed-in person's. It could never have answered. It now does what a person would do: look at the calendar, take each Teams meeting's join link, find the meeting and ask for its transcripts. That also covers meetings you were invited to, not only ones you organized.

None of it has touched a real tenant yet. That's the next test.
