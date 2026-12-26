# One curly quote, two text messages

*2026-12-26*

An agent with a Twilio account can text a customer that an order is ready. Twilio's own command line already does the sending, so `co twilio` calls it, keeps no key, and adds a preview. We wanted the preview to say what the message will cost.

Twilio charges by the segment. A segment holds 160 characters, but only of the alphabet that phones agreed on decades ago. One character outside it, and the whole message switches to an encoding with room for 70. This text has 124 characters:

```
Hi Sam, your order’s ready. You can pick it up at the counter between nine and five, any day this week. Bring the code 4417.
```

It takes two segments. The apostrophe in "order’s" is the curly one that word processors put in, and agents write it too. With a straight one it is a single message at half the price. So the preview counts, and says why:

```
This reaches a person and Twilio charges 2 segments. ... Without ’ it would be 1.
```

It stays quiet for a text in Chinese, where nearly every character would be on that list.

We ran Twilio's command line against a stand-in built from the API description that Twilio publishes. Then we let the stand-in take a message and cut the line before it answered. The command line printed "encountered an unexpected error" and suggested filing an issue. The message had been taken. An agent that reads "error" tries again, and the customer gets two texts. `co twilio send` now says that the message may have gone out, and to look at `co twilio messages` first.

`co twilio` is experimental. If it gets something wrong, write to aaron@openonion.ai with the command and what it printed.
