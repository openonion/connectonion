# Google said why, and we did not pass it on

Alice shares a file with Bob from the terminal and adds `--no-notify`, because
she will tell him herself. Bob's address has no Google account behind it. She
gets this:

```
Google request failed (HTTP 400). Inspect state before retrying a write.
```

There is nothing to inspect. The file was not shared, and trying again gives the
same answer. Google had sent the reason along with the 400: an address without a
Google account can only be invited by Drive's own email, so the email cannot be
turned off.

A wrong file ID was just as unhelpful. Reading one said "HTTP 404" and warned
about retrying a write, though nothing had been written.

## What changed

`co` already turns some of Google's reason codes into a sentence. Two more are
now on that list:

```
Google did not share it with that address. An address without a Google account
needs the sharing email: leave out --no-notify.
```

```
Google has no such item, or this account may not see it.
```

The second one names both possibilities because Google gives the same answer
for both.

Only the code is read. The rest of Google's answer can quote private text, so it
is still never printed.
