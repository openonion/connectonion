# Five copies by retry

*2026-12-26*

`co gmail send --at` holds an email on your computer and sends it when it is due. From the start, if the sender dies in the middle, the email is marked "may have been sent" and is not sent again. A second copy is worse than a question.

Before a release we tested it against a fake Gmail that took the email and then let the answer time out. The sender saw a timeout and tried again. It tried five times, Gmail accepted five copies, and then it reported that the email was not sent.

We had followed our own rule for a crash and forgotten it for a timeout. The request had gone out.

Being offline was the reverse case. The sender stopped on the check of which account is signed in, before any email had left. It died there, the other waiting emails stopped too, and the listing said "may have been sent" about an email nobody had sent.

So the question a retry has to ask is when the failure came. Before the request, nothing has left: wait a minute and try again, for as long as it takes. After a clear refusal, such as a rate limit, try again up to five times. After silence or a server error, stop and tell the person to look in their sent mail.

This ran on invented mail and a pretend clock. We have not pulled a cable during a real send.
