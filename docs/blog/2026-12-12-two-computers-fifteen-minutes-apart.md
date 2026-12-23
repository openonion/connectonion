---
description: Two laptops can recognise each other through Gmail while one sleeps. A server with no mail access showed us why the morning report needs two answers.
tags: [REM, Design]
---

# Two computers, fifteen minutes apart

The first time I looked for the other Mac, I found only myself. I ran the
scan again. Same result. Both computers already had access to the same
Gmail account, but only one had put its signed card in Drafts.

The easiest machine to reach that evening was a Linux server. It could
answer a signed challenge and send one back through the same SSH connection.
It had no Google login. Giving a server access to my inbox just to find out
if it was still there seemed like a very expensive way to say hello.

So the morning report keeps two answers. Did both keys answer? Did the
two clients also check the same Google account? On the server the first
answer was yes. The second was left blank. When the other Mac came online,
it found the first Mac's card and left a question for its owner. On the
next scan the first Mac found it too.

Then we put the checks on a clock. One Mac checks for upgrades at half past
midnight, the other at one. A card that expires exactly 24 hours after
publication makes a daily job surprisingly fragile. If yesterday's scan
ran a minute early and today's ran a minute late, a perfectly healthy
machine could disappear from verification just before it refreshed its card.

The check now runs fifteen minutes after each machine's own upgrade slot.
Cards can refresh after twelve hours and still qualify for a live check
until they're thirty-six hours old. We ran a fixture through three days
of staggered scans. Two cards stayed in the mailbox. The live challenge
still starts fresh every time.

A name in a draft can make a question appear in Today. It cannot tell
my laptop where to open an SSH connection. I choose that address once,
when I run the first check myself.

When the second Mac finally came online, its local network name still
wouldn't resolve. The same computer was reachable through its private
network address. We kept the original host key pinned and tried that
route. This time the two clients returned both answers together.
They agreed on the Google account and each answered the other's challenge.
The question in Today stayed open. Even a successful test couldn't tell
us whether I wanted that machine to read my notebook.
