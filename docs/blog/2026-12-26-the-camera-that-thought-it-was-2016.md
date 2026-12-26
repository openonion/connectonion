# The camera that thought it was 2016

*2026-12-26*

A drone comes home with a memory card full of files named `DJI_0042.MP4`. `co footage` copies such a card into one folder for each day. The copying was the easy half. The day was harder.

An MP4 file has a field for its date, and the standard says that date is in UTC. GoPro publishes sample videos for programmers, and those files carry a second clock: the time that the camera heard from satellites. So we put both clocks of ten samples side by side.

Seven cameras had written local time, seven or eight hours behind the satellites, which is California. One had written UTC. A HERO7 believed it was 1 January 2016, at 2:27 in the morning, while the satellites said 18 November 2019. A Fusion was 82 days behind. Both look like dates from the factory.

A folder named after that field would have been wrong for two videos out of ten, and by years for one of them.

So `co footage` compares the two clocks wherever both exist, and it prints which clock every time came from:

```bash
co footage show hero7.mp4
```

```json
{"time": "2019-11-18T23:42:08", "clock": "utc", "time_from": "gps",
 "note": "The camera's clock was wrong: it said 2016-01-01T02:27:42."}
```

When a video has only that one field, the answer is `utc-or-local`, and `--utc-offset` settles it.

For the copy we built a card of 201 videos and photos, stopped the command three times on its way, once with `kill -9`, and compared checksums at the end. All 277 files matched, side files included, and the card was unchanged.

`co footage` is experimental. If a file lands on the wrong day, write to aaron@openonion.ai with what `co footage show` prints for it.
