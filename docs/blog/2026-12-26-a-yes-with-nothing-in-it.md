# A yes with nothing in it

*2026-12-26*

`co planes` was written on a machine that could not reach adsb.lol, the volunteer network it reads. Its tests used a real answer that had been saved by hand. Today it ran against the live service for the first time, over Sydney airport, and crashed.

The planes had arrived. The crash came one step later, when it asked where they were going. Routes are a separate lookup, and that service was down. We had planned for that: an error code or a timeout leaves the routes unknown and still lists the planes. What came back was neither. It was 201, which means "created", and an empty page.

`co planes` now treats an empty answer as an unknown route and says so. Then we compared it with OpenSky, a different network. It listed seven planes in the air around the airport. OpenSky had all seven, less than two kilometres from where we put them, which is about what a plane covers between two readings.

A test built from a saved answer shows that the code can read that answer. It took a live run on a bad day to show the other kind.
