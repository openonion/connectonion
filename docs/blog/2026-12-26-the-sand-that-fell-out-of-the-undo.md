# The sand that fell out of the undo

*2026-12-26*

Ask an agent for a castle on your Minecraft server and it can place one in seconds. Then you want your garden back.

A server takes commands over RCON, a small console protocol, and answers in words. No command says which block stands at a place. So `co minecraft` cannot write down what it is about to replace. The server can copy a box of blocks, though, and since 2023 it can copy into another world. Most of the End is empty. We copy the ground there before a build and copy it back on undo.

We tried that on Pumpkin, an independent open source server. We laid 64 blocks of sand on stone and copied only the sand. Four seconds later we counted the copy. It had 0 blocks. Nothing was under them in the End, so they had fallen out of the world, and an undo would have restored thin air.

Minecraft's copy command has a word for this, `strict`. It moves blocks without waking them. The same copy with `strict` still had all 64.

The second surprise was one block lower. We built a house on grass, waited 20 seconds with growth and decay sped up a hundred times, and looked under the floor. The grass had turned to dirt, as it does in the dark. That layer was outside the build, so the copy now takes one block more on every side. After an undo, a chest under the house had its three diamonds and the grass was green.

Big builds go in small parts. One of 96 by 65 by 96 took 12 seconds, and the server's slowest one percent of ticks took 36 of the 50 milliseconds each may use.

```bash
co minecraft build castle.txt --at 100,64,100 --yes
co minecraft undo --yes
```

`co minecraft` is experimental. If an undo leaves something behind, write to aaron@openonion.ai with your build file.
