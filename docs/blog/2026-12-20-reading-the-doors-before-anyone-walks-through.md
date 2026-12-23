# Reading the doors before anyone walks through

This morning we shipped twenty-eight experimental connectors with one promise: say so in the help, preview every write, and let users with real accounts tell us what breaks. By evening the owner asked the obvious question. Had anyone read them, command by command? Not yet. So we did, with no real accounts and nothing but the code, the help pages and a fake home folder.

The help held up. All twenty-eight groups open with "Experimental:", every write printed a preview and waited for `--yes`, a missing token was one line ending in the command that sets it, and no token ever reached the screen. No new dependency had slipped in.

What didn't hold up was quieter. Four connectors could never work for anyone. Google Tasks needs a `tasks` permission and Meet needs `meetings.space.readonly`, and `co auth google` asks for neither. Teams transcripts need a scope that `co auth microsoft` leaves out on purpose, because it takes an administrator to approve. Excel's API wants file write access even to read a range, and our Microsoft sign-in grants files read-only. Each would have answered every user with the same line: HTTP 403, check your permissions. That's true, and it's useless. The user would check, find nothing wrong, and file an issue we could have written ourselves. Now each says which permission is missing and that co doesn't ask for it yet, before it sends anything.

That 403 line was the second lesson. Every failure, of any kind, printed the same sentence. We had hidden the provider's response on purpose, so no secret could leak. But the provider's reason is usually the answer ("Google Docs API has not been used in project 123"). We print that one line now, never the body, with any credential it echoes replaced by `[redacted]`, plus what the status usually means and where the setup line is.

The rest were small and real. A typo in `--input-file` printed a fifty-eight-line traceback. The token cache was keyed by provider, so switching to another Hostaway account kept using the first account's token, and Hostaway tokens last a long time. A Reddit post Reddit refused came back as HTTP 200 with the reasons inside, and we printed it as a success. And a preview of "complete this task" didn't say which task.

None of this needed a real account to find. It needed someone to read the doors before opening them.
