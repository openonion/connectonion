# Two hundred lines for no network

*2026-12-26*

Turn off the network and run `co status`. It prints your settings, and then a box of Python, file names and line numbers and all, ending near "Max retries exceeded with url". Two hundred lines and more, in our terminal. `co sms inbox` and `co announce` did it too. `co linear` and `co slack`, on the same laptop, said in one line that they could not get through.

A crash looks the same whether the program is broken or the wifi is off. Whoever sees it has to know which, and most people should not have to. An agent running the command reads all of it and may start looking for a bug.

The obvious repair is one message in each command, where it asks the server. But a command that uses the same library and has no message of its own falls through to one place, the one that starts `co`. It already caught this for another library, with a comment about keeping secrets out of the message. So that is where the line went: no answer from this server, check your connection, and before you repeat something that changes things, check whether it went through.

While there we ran a few commands on a machine with no identity. `co receive` and `co sms pair` crashed too. They say `co init` now.

We only pulled the plug on our own side. How a half-working network looks, we have not tried.
