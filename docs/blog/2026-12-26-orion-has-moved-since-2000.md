# Orion has moved since 2000

*2026-12-26*

"Take a picture of the Orion Nebula tonight" is a fair thing to ask an agent. Many telescopes already take orders from a computer, and ASCOM Alpaca is an open standard for giving them. `co telescope goto M42` looked like two steps: look up the place, send it.

A catalogue gives the nebula's place as 83.82 degrees across and 5.39 south. That is its place in the year 2000. The Earth's axis wobbles slowly, so the grid that astronomers draw on the sky turns with it. ASCOM's simulated telescope told us that it counts in today's grid.

We worked out the difference for this evening: 0.33 degrees. The full Moon is about half a degree wide. A telescope sent to the catalogue's numbers would have been off by two thirds of a Moon, and would have reported that it had arrived.

So `co telescope` asks the telescope which grid it uses and converts. We compared our formulas with astropy, the library astronomers use, on 300 random places and dates. The conversion was within 0.00002 degrees, and the height above the horizon within 0.01.

```
$ co telescope goto --ra 83.82 --dec -5.39 --yes
83.82 -5.39 is too low now: -4.5 degrees, and 10 is the lowest allowed. It is up in the
dark from 2026-12-26T18:50+00:00 to 2026-12-27T03:40+00:00.
```

That was five in the morning in the simulator's Sussex. The refusal comes with a time, so the agent can come back. The other refusal has no way round it. A target within 20 degrees of the Sun is never pointed at, because a telescope there can blind someone and burn the camera.

In the simulator the telescope pointed, was stopped halfway, took a picture and parked.

`co telescope` is experimental. If it points beside your target, write to aaron@openonion.ai with the target and the answer it printed.
