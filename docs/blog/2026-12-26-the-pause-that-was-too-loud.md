# The pause that was too loud

*2026-12-26*

The first pass over a talking video is dull work: find the pauses and cut them. DaVinci Resolve opens timeline files that other programs write, in its free version too. So `co resolve cut` writes one. A person opens it, sees every cut, and moves the ones that are wrong. The video itself is never touched.

Finding a pause needs a number: the level below which it counts as quiet. Our first version said -35 dB, and that worked on the first sound we gave it. Then we took the same 17 seconds of synthetic speech, with two pauses, and put more and more noise under them.

| Quietest moments | Pauses found at -35 dB |
|---|---|
| silence | 2 |
| -47 dB | 2 |
| -33 dB | 0 |

The third room was a little louder than the number. The pauses were still there for anyone listening.

FFmpeg can measure that room. Its `astats` filter gives a noise floor, the level of the quietest moments. `co resolve cut` now asks for it first, and calls anything up to 10 dB above it a pause. All three rows give 2. In a fourth, with noise at -23 dB and speech barely over it, it found only one of the two pauses. The answer shows the level it measured, so an agent can choose another.

To check the file, we made the same cuts with auto-editor, an open-source program that has an export for Resolve, and compared the two for four videos. Every clip had the same start and the same length, down to the frame.

`co resolve` is experimental. If a word is missing after a cut, write to aaron@openonion.ai with the line it printed.
