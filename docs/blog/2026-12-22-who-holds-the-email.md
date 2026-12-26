# Who holds the email?

`co outlook send --at +2h` has worked for months. Exchange keeps the message and sends it at that time, so the laptop can be closed. `co gmail send` had no `--at`, and the issue asking for it sat open from August. That wasn't because it was hard to write. Gmail's API has no field for a send time. Gmail's own "Schedule send" lives in its web and mobile apps, and nothing you can call reaches it.

So a Gmail `--at` means something different from Outlook's. Someone other than Gmail has to hold the message. We could hold it on our server, which is punctual, but then your mail and the right to send as you would sit there too. Or this computer could hold it, and then a closed laptop sends late. We picked the computer. Sending late is a smaller cost than having your sending access sit on our server.

We designed the command around that one sentence: this computer sends it, not Gmail. `--at` prints it when you schedule. `co gmail scheduled` shows what is waiting. After a reboot it starts the sender again and says it did. The message is built when you schedule it, so a missing attachment fails then, not at 3 a.m. A rename claims each email before it is sent, so two senders can't both send it, and a cancel can't race a send. If the sender dies in the middle, the email is marked "may have been sent", and we don't guess. Sending it twice would be worse than asking.
