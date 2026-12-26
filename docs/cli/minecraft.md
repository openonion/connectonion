# co minecraft

Build things on your own Minecraft server from a plain text file, and take the build back again.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co minecraft status                                    # players, version, time of day
co minecraft run "locate structure village_plains"     # a command that only reads runs at once
co minecraft run "time set day" --yes                  # any other command; without --yes it previews
co minecraft build castle.txt --at 100,64,100          # preview: size, blocks, what stands there now
co minecraft build castle.txt --at 100,64,100 --yes    # build it
co minecraft undo --yes                                # bring the old blocks back
```

## Setup

You need a Minecraft Java Edition server of your own. `build` and `undo` need version 1.21.5 or later. In its `server.properties`, set these and restart it:

```
enable-rcon=true
rcon.port=25575
rcon.password=<a password you make up>
```

Then tell `co` where it is:

```bash
co env set MINECRAFT_RCON localhost:25575
co env set MINECRAFT_RCON_PASSWORD <password> --secret
```

RCON is the remote console that every Java Edition server has. It is not encrypted, so keep it on this computer or in your home network. `co` warns when the server is somewhere else. Single-player games and Bedrock Edition have no RCON.

## The build file

One line for each block or box. Later lines replace earlier ones, so a hollow house is a full box with a box of `air` inside it.

```
# x y z block, or x y z x2 y2 z2 block
0 0 0 6 0 6 oak_planks
0 1 0 6 4 6 stone_bricks
1 1 1 5 4 5 air
3 1 0 oak_door[half=lower]
3 2 0 oak_door[half=upper]
```

x is east, y is up and z is south. `--at` says where `0 0 0` goes in the overworld. In the game, F3 shows where you stand. A block takes its states in brackets, as in Minecraft's own commands. Text on signs and things inside chests cannot be set.

## What build and undo do

1. The server checks every block name, before anything changes.
2. The server copies the place, and one block more on every side, into the empty space of the End, from 480, 0, 0 on, as far as the build is large. Anything your players put there is replaced. It moves the blocks without waking them, so sand does not fall and water does not run.
3. It places the blocks in parts of at most 16x16x16, so the game keeps running for the players.

`undo` copies the old blocks back, with what was in the chests. It knows the latest build only, once. It first counts the blocks kept in the End and stops if the number has changed. Players' own changes inside the box since the build go away too.

Not brought back: item frames, paintings, animals and other things that are not blocks, and water or lava that ran out of the box.

## Limits

- A build is at most 128 blocks long, wide and high.
- The server only changes places it has loaded. When no player is near, `build` names the `forceload` command that loads the place.
- Overworld only.
- `run` has the rights of the server's owner. `stop` shuts the server down.

Sources: [RCON packets](https://c4k3.github.io/wiki.vg/RCON.html), [clone](https://minecraft.wiki/w/Commands/clone), [execute](https://minecraft.wiki/w/Commands/execute). Issue [#4277](https://github.com/openonion/connectonion/issues/4277). Minecraft is a trademark of Mojang; this project is not connected with Mojang or Microsoft.
