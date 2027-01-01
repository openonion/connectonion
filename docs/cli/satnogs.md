# co satnogs

Listen to satellites that flew over: volunteers around the world record them with [SatNOGS](https://satnogs.org), an open network of ground stations.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co satnogs heard --lat -33.87 --lon 151.21                  # recorded nearby in the last 24 hours
co satnogs get 15736076 --output recordings                 # sound, signal picture, pictures, data
co satnogs passes --lat -33.87 --lon 151.21                 # what flies over in the next 12 hours
co satnogs passes --lat -33.87 --lon 151.21 --satellite ISS --height 10
```

## Setup

`heard` and `get` need nothing. `passes` works with an orbit library, 56 MB with numpy:

```bash
pip install 'connectonion[satnogs]'
```

A place name in place of `--lat` and `--lon` is looked up with Google Maps, which needs `co maps` set up.

## What a recording holds

`heard` asks the five nearest stations that were connected in the last three days, within 500 km (`--km`). It prints voices and pictures first, then the recordings with a confirmed signal, highest pass first.

| Field | Meaning |
|---|---|
| `sound` | there is a sound file. A station that receives pictures often keeps no sound |
| `voice_channel` | the frequency is one for voices, such as the space station's repeater. Whether anybody spoke, only listening tells |
| `pictures` | pictures the satellite sent. The METEOR-M weather satellites send the clouds below them |
| `data_frames` | files of decoded data, mostly telemetry |
| `signal_confirmed` | data was decoded, or a person or program saw a signal |
| `highest_degrees` | how high the pass went; 90 is straight up |

Most satellites sound like beeps and noise. Only recordings that SatNOGS rates good are listed; `--all` adds the others.

`get` makes a folder `satnogs-<id>` with the files and a `credit.txt`. Pictures come first, then at most 20 data files (`--frames`). The sound of old recordings has moved to the Internet Archive, and `get` prints its address there.

## Passes

`passes` reads the orbits of all satellites in the SatNOGS database once a day and does the rest on your computer, so the place is sent to nobody. It lists passes that climb to 60 degrees or more (`--height`), from the moment a satellite is 10 degrees above the horizon until it sinks below that again. Times are in this computer's time zone. A pass that is going on right now is left out.

It says when a satellite can be heard, which is not when it can be seen: that also needs a dark sky here and sunlight up there.

## Limits

- SatNOGS answers about 60 requests an hour without an account. A search uses up to five, plus one a day for each list it keeps in `co`'s own folder.
- Asking a station for its recordings shows SatNOGS roughly where you look.
- Recording a pass on demand is for people who run a station.
- `co planes` names aircraft. This command listens to satellites.

The recordings are public. SatNOGS says "Observation data are freely distributed under the CC BY-SA license", so name SatNOGS and the station when you publish one, and share it under the same licence. The page does not mention the sound files by name; ask SatNOGS first if a lot depends on it.

Sources: [Network API](https://docs.satnogs.org/projects/satnogs-network/en/latest/api.html), [what an observation holds](https://wiki.satnogs.org/Artifacts), [about SatNOGS Network](https://network.satnogs.org/about/). Issue: [#4310](https://github.com/openonion/connectonion/issues/4310).
