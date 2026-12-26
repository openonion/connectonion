# The listener that gave up on the wifi

*2026-12-26*

`co outlook listen` runs in the background and looks at a mailbox every minute. It was built to survive a bad network: a dropped connection is logged and tried again, a little later each time. A test proved it.

A laptop that sleeps overnight breaks it anyway. By morning the Microsoft token has expired. The lid opens, the wifi is still coming up, and the listener's first request is not for mail at all. It is for a new token. That request goes through a different piece of code, which reports "cannot reach the authorization service" under its own name for the problem. The listener knew only the mail service's name for it, took the unknown one for a refusal, and stopped with the exit code that means a person has to act. Nothing restarts a listener that says that. Mail stopped arriving, and the wifi came back a few seconds later.

It now tries again, for a missing network and for an answer that is not from the sign-in service at all. A sign-in that really was revoked still stops it.

We found this by reading the code and reproduced it with an expired token and a faked network, not with a sleeping laptop. The old test had raised the error from the place we expected. The same failure can arrive under two names, and the one nobody tested was the one a laptop meets every morning.
