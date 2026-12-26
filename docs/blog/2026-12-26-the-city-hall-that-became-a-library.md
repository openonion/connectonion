# The city hall that became a library

*2026-12-26*

`co maps` asks Google where a place is and how long the trip takes. Google wants a Cloud project for that and bills each request. People with an Apple developer account have a second official map, so `co maps` can now ask Apple, with the same two commands and the same shape of answer.

To make the shapes match, we took the example answers from Apple's reference and passed them through the code. The example for directions asks for a route in San Francisco. Its destination is "San Francisco City Hall, CA".

The answer begins like this:

```json
"destination": {"name": "San Francisco Public Library - Mission Bay",
                "formattedAddressLines": ["960 4th St", "San Francisco, CA  94158", "United States"]}
```

That is a library, more than two kilometres from City Hall. The routes that follow lead there, with street names, distances and minutes. Nothing marks it as a guess.

Our Google answer has only ever printed the routes. Copying that shape would have dropped the one line that gives the mistake away, and an agent would have told somebody that City Hall is eight minutes away.

So the Apple answer keeps `origin` and `destination` as Apple understood them, each with its address and a link that opens in Apple Maps, and asks the reader to check them.

```bash
co maps route "Town Hall Sydney" "Bondi Beach" --with apple
```

Apple's licence limits this map to work on your own apps and websites. The guide quotes the sentence.

This part of `co maps` is experimental. If a route goes to the wrong place, write to aaron@openonion.ai with the command and what it printed.
