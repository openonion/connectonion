# When a WeChat quote arrives alone

A reader opened a saved quote and saw one message. There were six in our test conversation. The first request had succeeded, but the second one, for the surrounding messages, had hit a temporary outage. Nothing on the screen explained the gap.

REM now keeps the quote in view and shows the connection state in the conversation header. It retries the same read while the panel is open. Closing the panel cancels the read. If access to more messages is restricted, REM says so and stops.

We also tried scrolling to the end, then immediately back to the beginning during a retry. The reader checks which edge is visible when the request finishes. Earlier messages can arrive above the line you are reading without making you scroll again.

[See the interrupted and restored conversations](../acceptance/rem-history-recovery/README.md)
