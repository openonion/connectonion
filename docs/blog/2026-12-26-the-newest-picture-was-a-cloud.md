# The newest picture was a cloud

*2026-12-26*

"Show me this place from space" is one sentence. Two archives can answer it for free: Europe's Sentinel-2, with a pixel for every 10 metres, and Landsat, with a pixel for every 30 metres and pictures back to 1982.

We asked Microsoft's open catalogue of both for the newest picture of Sydney Harbour. It was from that same morning, and 95 percent cloud. The clear one, at 5 percent, was five days older.

So `co satellite search` puts the clouds next to every date, and `--clouds 20` leaves the worst out. The number needs a warning, which the command prints each time: it describes the whole scene, 110 kilometres across. The harbour can be clear on a cloudy day.

```bash
co satellite search --lat -33.857 --lon 151.215 --since 2026-06 --clouds 20
co satellite get <picture ID> --lat -33.857 --lon 151.215 --km 5 --output harbour.png
```

The second problem was size. A Sentinel-2 scene is 10,980 pixels on each side, and five kilometres around the harbour are 500 of them. The files are built for this: an index at the front, then the picture in tiles. `co satellite` reads the index and the few tiles it needs.

That meant writing a small reader, so we checked it against GDAL, the program that most maps are made with. We built two scenes of the same shape as the real ones, cut eight squares out of them with both, and compared every pixel. All eight were identical.

One detail nearly put Sydney in the wrong place. Landsat counts metres north from the equator even in the south, so Sydney lies at minus 3.7 million. Sentinel-2 adds ten million to avoid the minus sign. A reader that knows one of the two misses the other by a quarter of the planet.

`co satellite` is experimental. If a picture shows the wrong place, write to aaron@openonion.ai with the command.
