# When did the password leave the tab?

*2026-12-25*

A Chrome test signed in to a local site and reached the invoices page.
Then it found part of the test password in the network log. The next
build passed the same test.

The recorder made its decision when a request finished. It compared
Chrome’s start time with a window measured in Python. Moving the reported
start time two seconds ahead reproduced the failure. The recorder treated
a sign-in POST as ordinary traffic and saved the form body.

The tab now marks the request as it goes out. That decision stays with
the request through completion and follows redirects. A delayed response
can arrive after the sign-in is over and the recorder still leaves the
URL, headers and body out of both the tab history and the HAR file.

The browser test still checks both sides. The local server has to receive
the password and the browser’s records have to leave it out.
