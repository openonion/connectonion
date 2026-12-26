# The search that did not exist

*2026-12-26*

NetEase Cloud Music (网易云音乐) has published a command line for agents, `ncm-cli`. We wanted `co ncm search` to be one line on top of it, so we installed it and ran a search the way its README does:

```
$ ncm-cli search song --keyword "Joe Hisaishi"
error: unknown command 'search'
```

The version was the newest. `ncm-cli commands` listed play, pause, volume, a queue and uploads, and no search. The change notes point to the reason, in half a line: a "dynamic command system". The program ships with the player. Search, recommendations and playlists come from NetEase's servers, and we had neither a sign-in nor a way to reach them.

An agent that reads "unknown command" looks for a typo, or tells its user that the feature is gone. `co ncm` turns that answer into the step that helps:

```
ncm-cli answered: error: unknown command 'search'. Next: ncm-cli login. ...
```

The other surprise was quieter. We asked `ncm-cli` to play a song while signed out. It answered `"success": false` and exited with 0, the number that means all went well. A script that checks only that number would report music in a silent room. `co ncm` reads the answer.

NetEase's guide also asks agents to attach a summary of what the user said to every search. `co ncm` sends the search words in a fixed sentence and nothing more of the conversation.

The part that takes time is the key: a person applies for one on NetEase's open platform, with a verified name.

`co ncm` is experimental. If it plays the wrong song, or none, write to aaron@openonion.ai with the command and what it printed.
