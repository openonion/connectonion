# Sixty changes while reading the news

*2026-12-26*

A headband that reads brain signals could tell an agent one useful thing: this person's signal has changed, look again before you interrupt. For that, `co eeg watch` has to stay quiet while nothing changes.

We wrote the obvious rule first. Record two quiet minutes, look at the signal every four seconds, and call it a change when a rhythm is a quarter stronger or weaker than in those two minutes.

Then we needed a real head. OpenBCI, who make open headsets, publish a 22-minute recording with notes from 2013. The person read the news on a phone for five minutes, did a breathing exercise for fifteen, and read the news again.

In the first five minutes, with somebody reading the news and nothing else, that rule reported 60 changes. An agent that listens to this learns to ignore it.

The signal really does move that much. In the two minutes of the baseline itself, nine of ten windows had between 0.6 and 4 times the usual alpha. A quarter is nothing.

So the baseline now keeps that range too. A level is "usual" while it stays where nine of ten windows of the baseline were, and `watch` looks at the middle of a whole minute. On the same recording it prints one line in the first five minutes, the one that says all is usual. Over the remaining 17 minutes it prints 25 more, where the older rule printed 172.

```json
{"after_seconds": 60, "signal": "good", "theta": "usual", "alpha": "usual", "beta": "usual"}
{"after_seconds": 520, "signal": "good", "theta": "usual", "alpha": "usual", "beta": "lower"}
```

The second line falls in the breathing exercise. We do not say what it means, and neither does the command. It knows that the signal differs from the person's own usual, and that is all it knows.

`co eeg` is experimental and not a medical device. If it talks too much or too little on your headband, write to aaron@openonion.ai with the model and the lines it printed.
