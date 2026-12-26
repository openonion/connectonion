# The sprinkler that could not hear

*2026-12-26*

The sprinkler starts at six, and it is raining. The timer on the wall has no idea. An agent can read a forecast, so `co garden` gives it the other half: a way to tell the controller to wait.

```bash
co garden skip --hours 24 --yes
co garden water "Front lawn" --minutes 10 --yes
co garden stop
```

It works with Rachio controllers, whose maker documents an interface and gives every owner a key.

The part we looked at hardest was `stop`. We built a stand-in for Rachio from its reference pages, with two controllers. One was at home. The other was offline. Then we opened a valve and stopped it.

Rachio's pages say that a stop is answered with "204", which means received, with nothing more to say. The stand-in said that for both controllers. Our first version printed both names under `stopped`. The second controller had not heard a word.

Now `stop` tells every controller first and complains later, so a problem with one never delays the next. Then it asks each one that is online what is running, and waits until the answer is nothing. A controller that is offline gets its own line: the stop may not have arrived, and if water runs there, close the tap.

`water` learned the same habit. It answers when Rachio reports the zone as running. The end time travels with the start, at most 60 minutes, so a laptop that goes to sleep does not leave a lawn under water.

Skipping has a risk of its own. Forecasts can be wrong, and plants dry out quietly. The guide shows an evening schedule in which the agent tells you after three skips in a row.

`co garden` is experimental. If your controller does something else than the command says, write to aaron@openonion.ai with both.
