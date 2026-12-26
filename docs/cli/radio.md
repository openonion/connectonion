# co radio

Find a live radio station anywhere in the world and play it on this computer.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co radio search --country Japan --tag jazz
co radio search --state "New South Wales" --tag news
co radio search "bbc world service" -n 3
co radio play STATION_ID --minutes 30        # starts now, in the background
co radio now                                 # which station, and the song if it says so
co radio stop
```

## Setup

Searching needs nothing. Playing needs [mpv](https://mpv.io), a free player:

```bash
brew install mpv        # macOS
sudo apt install mpv    # Debian, Ubuntu
```

Playing works on macOS and Linux. On Windows, open the station's page from the search.

## Finding a station

The list is [Radio Browser](https://www.radio-browser.info), which volunteers keep up. It needs no key and its data is in the public domain. `search` shows only stations that worked at the last check, most played first, each with its `id`, country, state, language, tags, codec, `kbps` and web `page`. `more` says whether further stations match.

Many entries name no city. Try the city as `--state` or in the name, or search by country and tag. `--country` takes two letters such as `JP`, or the English name. Tags such as `ambient` or `nature` find background sound.

## Playing

`play` returns once mpv is making sound, or says within about ten seconds that the station is dead. It then keeps playing after the command has ended, for 60 minutes unless `--minutes` says otherwise (24 hours at most).

There is one station at a time. A second `play` stops the first station before it tries the new one, so if the new one is dead, nothing plays. When a station drops the connection, playing ends and `now` answers `"playing": false` with the station it was.

`stop` ends only the player that `co radio` started. mpv runs without your own mpv settings. The volume is the computer's.

When a station plays, `co` tells the directory once. That count is how it ranks stations. The directory's servers and the station see your internet address, as with any web page.

## Using it in a video

The list is free and what a station broadcasts is not. Most music on air is protected, so a video that has it in the background can get a copyright claim. A talk station or a few seconds of sound is easier, though speech can be protected too.

Sources: [Radio Browser API](https://api.radio-browser.info/), [API reference](https://docs.radio-browser.info/), [mpv manual](https://mpv.io/manual/stable/), [YouTube copyright claims](https://support.google.com/youtube/answer/6013276). Issue [#4334](https://github.com/openonion/connectonion/issues/4334).
