# co midi

Write a melody or chords as a MIDI file, read one back as notes, and play it on a connected instrument or music app.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co midi write verse.json verse.mid                   # notes, chords and tempo to a file
co midi read verse.mid                               # the same shape back, as JSON
co midi read song.mid --summary                      # only the tracks, for a long song
co midi ports                                        # what is connected right now
co midi play verse.mid --port "IAC Driver Bus 1"     # play it live, at once
```

`read` prints the shape that `write` takes. To change one chord: read, edit, write to a new file. A file that exists is never replaced.

## Setup

```bash
pip install 'connectonion[midi]'
pip install mido                     # enough for write and read
```

`play` and `ports` use python-rtmidi. It comes ready-made up to Python 3.12. From 3.13 on, pip builds it, which needs a C++ compiler: `xcode-select --install` on a Mac, `libasound2-dev` too on Debian and Ubuntu.

## The song

```json
{"tempo": 96, "time": "4/4", "tracks": [
  {"name": "Piano", "program": 0, "notes": [
    {"at": 0, "notes": ["D3", "F3", "A3"], "beats": 4},
    {"at": 4, "notes": ["G3", "B3", "D4"], "beats": 4, "velocity": 100}]},
  {"name": "Kit", "drums": true, "notes": [{"at": 0, "notes": ["C2"], "beats": 0.5}]}]}
```

- `at` and `beats` count quarter notes, from 0, also in 6/8.
- `C4` is middle C. GarageBand calls the same key C3, so its names are one octave lower.
- `program` is the General MIDI sound, from 0: 0 piano, 24 guitar, 32 bass, 48 strings. The app or instrument that opens the file has the last word on the sound.
- `"drums": true`: C2 is the kick, D2 the snare, F#2 the closed hi-hat.
- Left out, `velocity` (how hard a key is hit, 1 to 127) is 80, `tempo` 120 and `time` 4/4. A bare list of notes is one track.

`read` writes sharps for flats, so Bb3 comes back as A#3. `left_out` counts what the shape has no place for, such as pedal, pitch bend and later tempo changes. Those are gone when you write the notes again.

## Playing

`play` sounds at once and returns when the song ends. End the process, or press Ctrl-C, to stop: every note is turned off first. `kill -9` leaves no chance for that, and a held note then rings on.

System messages inside a file are not sent, because they can overwrite the sounds saved in an instrument.

For GarageBand, drag the `.mid` file into a project. To play into it live, a person first turns on the IAC Driver in Audio MIDI Setup, once. Windows has no such bridge built in, so there `play` reaches connected instruments. `co` cannot choose an instrument in GarageBand, press record or export a song: we found no documented way in.

Sources: [mido](https://mido.readthedocs.io/en/stable/), [MIDI files in GarageBand](https://support.apple.com/en-au/guide/garageband/gbndd01649ed/mac), [MIDI between Mac apps](https://support.apple.com/en-au/guide/audio-midi-setup/ams1013/mac). Issue [#4262](https://github.com/openonion/connectonion/issues/4262).
