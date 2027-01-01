# The chord that would not stop

*2026-12-26*

An agent can suggest four chords for a chorus in words, and you cannot hear words. MIDI is the old, open way to write down notes that every synth and music app reads. `co midi write` turns a short list of notes into a MIDI file, and `co midi play` sends one to a connected instrument.

Writing went smoothly. We gave it twelve beats of D minor, G and C with a bass line, rendered the file with FluidSynth and measured the sound. The strongest pitches half a second in were D2, F3 and A3. MuseScore opened the same file and showed the same notes at 96 beats a minute.

Playing had a trap. A MIDI instrument gets "key down" and, later, "key up". Between the two it holds the note, and it has no idea whether the program that pressed the key is still there. Agents run commands with a time limit, and when the limit comes the system ends the process.

So we played an organ chord meant to last 30 seconds and had the process ended after a few. We recorded the synth. With a plain player the loudness stayed the same, around 650, until our recording stopped. Nobody was playing any more, and the organ did not know.

`co midi play` now catches that signal, lifts every key it had pressed, and then leaves. In the same recording the level falls from 624 to 0 within two seconds.

```bash
co midi write verse.json verse.mid
co midi ports
co midi play verse.mid --port "IAC Driver Bus 1"
```

`kill -9` still leaves a ringing chord, because it gives a program no last word.

`co midi` is experimental. If a note is wrong, or stays, write to aaron@openonion.ai with the file and the name of your instrument.
