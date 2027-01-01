# Which server said no

Microsoft's mail server had a bad minute and answered 500. The notebook wrote down that the sign-in service could not refresh your credentials, and told you to run `co status`.

`co status` would have found nothing wrong, because nothing was wrong with the sign-in.

Both failures carried the same internal code, `provider_unavailable`. One came from the mail server, the other from our own service that renews logins. The code that writes the notebook knew only the second meaning.

Gmail had a smaller version of the same problem. A failed read was saved as `HttpError`, which says that something went wrong with the web and nothing more. The number that explains it was thrown away.

Now the notebook keeps the number: `Outlook read failed: HTTP 429 Too Many Requests`. That one means wait. A 500 means the trouble is on their side. Neither asks you to sign in again. When the sign-in service itself fails, the old sentence is still there, and now it is true.

The night card gains from this too. It already looked for a status in that sentence, to choose between "throttled" and "server error", and never found one.

The report asked for the full error message. We still leave that out, because a provider's message can hold a piece of your mail or a token. The status number, with its standard name, is enough to act on and gives nothing away.
