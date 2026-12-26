# co ncm

Search and play NetEase Cloud Music (网易云音乐), through NetEase's own program `ncm-cli`.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co ncm search "久石让"                                          # songs, each with two IDs
co ncm daily                                                   # today's recommendations
co ncm play 330AC3639A5C32EE474A474D64654431 1455581208        # starts at once
co ncm state                                                   # what is playing
co ncm stop                                                    # stops it and empties the queue
co ncm playlist create "Focus"                                 # shows it; --yes makes it
```

NetEase's JSON is printed unchanged. `play` needs both IDs of a song: the long one of 32 letters and digits, then the one in digits. A song with `visible: false` cannot be played. For a whole playlist add `--playlist` and give the playlist's IDs.

## Setup

```bash
npm install -g @music163/ncm-cli      # Node.js 18 or later
ncm-cli configure                     # app ID, private key, player
ncm-cli login                         # scan the code with the NetEase Cloud Music app
brew install mpv                      # the player; on Linux: sudo apt install mpv
```

The app ID and private key come from [NetEase's open platform](https://developer.music.163.com/st/developer/apply/account?type=INDIVIDUAL), which has an application for individuals. The account has to be verified with a real name. We found no published waiting time. `ncm-cli` keeps the key and the sign-in; `co` never reads them.

## When a command is "unknown"

`ncm-cli` holds only the player's commands. Search, recommendations and playlists reach it from NetEase's servers. Without a sign-in or a network it answers `unknown command 'search'`, and `co` then names the sign-in.

## What is sent

NetEase's guide asks for a summary of the user's request with every command that is not about the player. `co` sends a fixed sentence there: `Search songs: ` and the search words, `Daily recommended songs`, or `Create a playlist: ` and its name. Nothing else of the conversation goes out.

## Limits

- It plays on the computer that runs `co`, through its speakers.
- Adding songs to a playlist, the queue, volume, podcasts and uploads: `ncm-cli commands` lists them after the sign-in.
- NetEase limits how many requests a key can make. Its answer then says so.

Sources: [NetEase's skills](https://github.com/NetEase/skills), [ncm-cli](https://www.npmjs.com/package/@music163/ncm-cli). Issue [#4245](https://github.com/openonion/connectonion/issues/4245).
