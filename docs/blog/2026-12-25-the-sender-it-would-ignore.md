# The sender it would ignore

*2026-12-25*

`co grokbot send` mails a task from your agent's own address. We nearly
copied that for OpenAI's dots. Then we read one line in OpenAI's guide:
only you can give your dot tasks by email, from the address you use
for ChatGPT.

Sent from the agent, the mail would leave without an error and the dot
would never act on it. You would be left waiting for a report.

So `co dots send "Compare these two vendors"` goes from your own Gmail
or Outlook. If neither is connected, it stops and names the command
that connects one.

The return trip has a gap too. OpenAI does not say whether a dot can
install `co`. Its guide does say a dot may reply to people in Cc, so
your agent is in Cc. A dot that cannot run `co report` can still
answer, and the answer lands in `co email inbox`.
