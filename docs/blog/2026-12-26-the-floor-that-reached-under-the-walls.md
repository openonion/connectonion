# The floor that reached under the walls

*2026-12-26*

"Will the sofa fit?" takes a tape measure, a drawing and some patience. A recent iPhone can scan a room while you walk around it, and Apple's RoomPlan turns the walk into walls, doors and furniture with sizes. `co room` reads that file and does the arithmetic.

RoomPlan exports two kinds of file: JSON, and a 3D model called USDZ. A public project on GitHub holds ten iPad scans of rooms with both, so we compared them. One room had 13.1 square metres in the JSON and 15.7 in the USDZ. All ten floors were too large, by 14 to 29 percent.

The 3D model gives its floor and walls a thickness of 16 cm and draws it outwards, so the floor reaches under the walls on every side. Half of the walls also run 16 cm past the corner. On screen it looks right. Measured in it, a sofa 30 cm too long would have passed.

`co room` now takes that thickness off again. Eight of the ten floors then agree to the second decimal. In the other two the model had already swallowed a niche, so the guide says to export JSON when the app has it.

Then we asked for furniture and drew each answer. In one plan a table stood neatly in a corner where the scan had no wall. The numbers had said "fits". Only the picture showed that the scan knew nothing about that corner. Such gaps are now listed, and nothing is placed in them.

```bash
co room fit living-room.json --item "sofa 220x95x85" --out sofa.svg
```

A scan is still a few centimetres off. When less than 5 cm decide, the answer is "measure by hand".

`co room` is experimental. If it is wrong about your room, write to aaron@openonion.ai with the command and the size you measured.
