# co room

Ask a room that you scanned with an iPhone how big it is, and whether the sofa fits.

**Experimental:** if an answer is wrong, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed. Leave the scan out: it shows your home.

```bash
co room show living-room.json                               # walls, doors, windows and furniture, in cm
co room plan living-room.json --out plan.svg                # a floor plan with wall lengths
co room fit living-room.json --item "sofa 220x95x85"        # width x depth x height
co room fit living-room.json --item "sofa 220x95x85" --without "sofa 1" --out sofa.svg
```

`--without` takes a piece out first, by its name in `show`. That is how you ask about a new sofa in place of the old one. `--out` draws the plan with the item in its place.

## Setup

Nothing on the computer. For the scan you need an iPhone or iPad with the LiDAR sensor, iOS 17 or later, and an app that uses Apple's RoomPlan and exports its result. Several in the App Store do. Walk around the room, export, and send the file to your computer.

| Export | What it holds |
|---|---|
| JSON | everything. Take this one when the app offers it |
| USDZ | walls, doors, windows, furniture. No openings without a door, and the floor can miss a niche |

The file is read on your computer and sent nowhere. The agent gets sizes and names of furniture.

## What `fit` checks

It is geometry. The same file and size always give the same answer.

1. **Does it stand?** On free floor, square to one of the walls, touching something on two sides. It tries spots against a wall first. With a height, it may stand under a cupboard that hangs higher.
2. **Do the doors open?** A scan does not say which way a door opens, so the floor on its inner side stays free as deep as the leaf is wide. A door over 120 cm counts as two leaves.
3. **Can you still walk?** To the item, to every door, and to each piece of furniture you could reach before, on a way about 70 cm wide.
4. **Does it get in?** Its smallest side against the width of the widest door, its middle side against the height. Without a height only the upright item is checked.

| Answer | Meaning |
|---|---|
| `fits` | with 5 cm to spare |
| `measure by hand` | it depends on less than 5 cm, which is what a scan may be off |
| `only in the way` | it can stand there, and it blocks a door or a way. `why` says which |
| `does not fit` | no free floor, or no door, is large enough |

The answer also names a place: which wall, and how far from its left end when you face it. Wall numbers are on the plan. The plan draws an item that fits with its 5 cm to spare, and a doubtful one 5 cm too small. A crowded room can take several seconds.

## Gaps

`show` lists as `gaps` the sides of the floor, from half a metre up, where the scan has no wall. It may be a way through or a corner nobody pointed the phone at. `fit` keeps 70 cm free there, and the plan draws it as a red dashed line.

## Limits

One room on one storey per file. A curved wall counts as straight. Stairs, lifts, the hall and the turn behind the door are not in the scan. Things that lie on the floor are missing too: RoomPlan sees large furniture. Scanning from the agent itself would need an iPhone app of our own.

Sources: [Apple RoomPlan](https://developer.apple.com/augmented-reality/roomplan), [CapturedRoom](https://developer.apple.com/documentation/roomplan/capturedroom). Issue [#4405](https://github.com/openonion/connectonion/issues/4405).
