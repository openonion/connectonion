# Eight seconds for one answer

The Mac was already running REM. In a pairing check, we delayed the first relay response and left the network available for everything else. Eight seconds later the helper reported that the Host was unavailable. The retry had no time left to run.

Cutting the first request short would have lost slow but useful answers. An earlier check had succeeded after more than six seconds. Instead we kept the original request alive. If it is still waiting at three seconds, a second read can answer the same question. If both are waiting at six seconds, the existing direct connection check gets a turn. They share the original deadline.

With the first response delayed, the helper reached the point just before issuing a code in 5.15 seconds. With both delayed, the direct check verified the expected Host in 7.12 seconds including local checks. These are individual trials on one Mac. A phone on another network may have a different route.

We stopped at that boundary on purpose. A second read can recover a missed answer. A second invitation can invalidate the code someone is already scanning.
