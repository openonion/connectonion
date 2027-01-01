# The fire that was three kilometres from itself

*2026-12-26*

A person is in a meeting, and there is a fire near their parents' house. The official app is on the parents' phone. `co warnings` lets an agent look at the NSW Rural Fire Service's public list for both homes and say what is near.

The question is how far away a fire is, so we looked at how the list gives a position. Each fire has a point, and some also have a drawn outline. This morning the fire on Little River Road covered 2 hectares. Its point was 2.8 kilometres away from its own outline.

For somebody who wants to hear about fires within 5 kilometres, that decides whether they hear about it. So `co warnings` measures to both and gives the shorter distance.

Time was the second trap. The Rural Fire Service publishes the same fires in several formats. In one of them the time was written as `25/12/2026 5:24:00 AM`, without a time zone, next to a text that said 16:24. Read as Sydney time, a new entry looks eleven hours old. We use the format that writes the zone, and that also says when the whole list was made.

That last time matters most. When the list is more than 90 minutes old, or the page does not load, or one entry cannot be read, the command fails:

```
I can't see the warnings right now: the newest list is from 2026-12-26T13:38:08+11:00,
too far from this computer's time, 2026-12-26T16:58:09+11:00. This does not mean that there are none.
```

It covers fires in New South Wales and nothing else. The Bureau of Meteorology's terms for storms and floods do not clearly allow a tool like this one, so those wait.

`co warnings` is experimental and does not replace the official app, the radio or a call to 000. If it gets a fire wrong, write to aaron@openonion.ai.
