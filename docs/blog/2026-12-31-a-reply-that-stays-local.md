# Testing a reply without sending it

A second copy of an event arrives after an agent has replied. The reply
can be beautifully written and still be a mistake. The useful question
is whether the agent tried to send it twice.

The communication example uses synthetic messages and a local receipt
for each attempted action. The email and Feishu cases can forbid an
action as well as require one. We checked that both suites load and
contain the expected cases. A working suite still leaves a separate
question for a live integration test. Did the message reach the right
thread?
