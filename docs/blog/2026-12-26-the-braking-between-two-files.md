# The braking that fell between two files

*2026-12-26*

A dashcam records one long drive as many short files, usually a minute each. When something happens on the way home, it is somewhere in forty of them. We wanted `co dashcam find` to say which one.

Many cameras store the satellite speed inside the video, so hard braking can be read without watching anything. We needed to know how hard is hard. comma.ai once published the speed of a real 17-minute drive, 20 values a second. Its sharpest ordinary stop was 2.5 m/s². We set the line at 3, and that drive gave no false alarm.

Then we cut the drive into 17 files the way a camera does, and added one event of our own: from 85 down to 50 km/h in two seconds, as when somebody cuts in. `find` answered with an empty list.

We had placed it at the end of the seventh file. One half of the braking was in that file and the other half in the next one. Each file alone showed a car that slowed a little.

The speed now runs on from file to file, and the same drive gives one moment:

```json
{"file": "20261225_182712_NF.mp4", "at": "00:00", "braking_m_s2": 4.9, "score": 1.6}
```

`clip` had the same edge to cross. Ten seconds before the braking lie in one file and twenty seconds after it in another, so it takes both and writes one video of 30 seconds.

What happened there is left to the agent, which looks at six pictures around the moment. Satellites and a microphone can say where to look, and that is all they say.

`co dashcam` is experimental. If it misses a moment, write to aaron@openonion.ai with your camera's model and what `co dashcam list` prints.
