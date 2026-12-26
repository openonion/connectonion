# How many times should I choose?

I ran `co auth google` in a test environment to read an email. Google warned me that the app was unverified. On the way to the inbox I had also been asking for access to Drive, YouTube and my contacts.

Our first fix was a checklist. I picked two read permissions in the terminal and checked the address returned by the live service. It contained exactly those two permissions plus account identity. Then I realized what the next person would have to do. Learn how to navigate a terminal checklist, switch to the browser and consider the permissions again.

We removed the first checklist. Google handles the choices on its own page. People who already know the precise scope names can still use `--scopes` to narrow what gets requested. That matters because Google controls the grouping and can still show a warning.

The interesting test came after the browser returned. We simulated a user granting only permission to send mail. The saved connection contained just that permission, but our send command still tried to check for inbox access. We fixed that check and tried again. In the test, the direct send reached the mocked sender and the inbox stayed closed.
