# Eight seconds for one answer

The Mac was already running REM. In a pairing check, we delayed the first relay response and left the network available for everything else. Eight seconds later the helper reported that the Host was unavailable. The retry had no time left to run.

Cutting the first request short would have lost slow but useful answers. An earlier check had succeeded after more than six seconds. Instead we kept the original request alive. If it is still waiting at three seconds, a second read can answer the same question. If both are waiting at six seconds, the existing direct connection check gets a turn. They share the original deadline.

With the first response delayed, the helper reached the point just before issuing a code in 5.15 seconds. With both delayed, the direct check verified the expected Host in 7.12 seconds including local checks. These are individual trials on one Mac. A phone on another network may have a different route.

That made the wait more reliable. It was still a wait, and it raised a better question: why does the code wait at all? It holds this computer's address and a one-time secret, and both are made on this computer. Nothing in it needs the network.

So `co rem open --live --pair` now prints the code first and checks the connection afterwards. A line under it says "Connecting", then "Ready", or why the phone can't get through yet. If you scan too early, the code isn't lost. Only the Host can spend it, and a Host that isn't there can't.

We still make just one code per run. A second read can recover a missed answer. A second invitation would cancel the code someone is already scanning.
