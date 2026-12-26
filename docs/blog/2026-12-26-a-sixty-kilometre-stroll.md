# A sixty-kilometre stroll

*2026-12-26*

"Something green, three hours, no big climb." OpenStreetMap knows a great many marked walks, with their paths drawn by volunteers. `co hike` asks for the ones near a place, measures each, and keeps those that fit.

For the first real run we loaded a piece of the map around Bayreuth in Germany into a map server on our own machine, and asked for a walk of at most four hours. The answer looked good. One suggestion was the Rotmain-Wanderweg: 9.9 km, 2.9 hours.

The Rotmain-Wanderweg is 60 km long.

A route on the map is a list of paths. Our piece of the map ended at its edge, and 202 of the route's 238 paths lay outside. The server had listed them all the same, each with an empty shape. We measured what was left and called it the walk.

An error would have been harmless. A short, confident number sends someone out in the afternoon. So a route now needs every one of its paths before it gets a length. If one is missing, `co hike show` says how many, and `co hike near` does not suggest the walk.

The climb had a quieter version of the same problem. Satellite heights wobble by several metres, and adding up every wobble turned a nearly flat 4.8 km nature trail into 86 metres of climbing. Changes under 10 metres are now ignored, which leaves 30. The guide says how that is done and where it goes wrong.

```bash
co hike near --lat 49.99 --lon 11.53 --hours 3 --climb-max 400
co hike gpx 1798924 --out walk.gpx
```

There is much that a map does not know: a fire, a flood, a bridge that was taken away last week. Every answer says so, and `co hike` never calls a walk safe.

It is experimental. If a length or a climb is wrong, write to aaron@openonion.ai with the route's number and what you measured.
