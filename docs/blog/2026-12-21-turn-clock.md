# The reply that took minus one minute

A Bot did a quarter second of work. The Host reported that the reply took minus one minute.

In the test we turned the system clock back while the Bot was running. The Host used the date on the clock for two questions. When was the session updated? How long did the turn take?

The date is useful for the first question. For the second we now use Python’s monotonic clock, including when the turn fails. In the same test the recorded duration is now 250 milliseconds. The updated time still reflects the corrected date.

Keeping that distinction on the Host also means a phone reconnecting later can show the same measurement as the Mac.
