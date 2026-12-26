# co scores

Follow a football match and run a command when your team scores, such as one that turns a lamp red.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co scores next "Leverkusen" --league bl1       # the next matches, and how late the last scores were
co scores live "Leverkusen" --league bl1       # the score now
co scores watch "Bayer 04 Leverkusen" --run "co light set light.desk red" --delay 40
```

No account and no key.

## Where the scores come from

[OpenLigaDB](https://www.openligadb.de/) is a free database that volunteers type in by hand. It has the German leagues and cups, and also the Premier League, the Champions League and others.

**How late a score is depends on who types it.** `co scores next` shows it for your team: `last_change_hours_after_kickoff` says when somebody last touched each of its recent matches. A match lasts about two hours, so 2 to 3 means that it was complete soon after the final whistle, though each goal may have come minutes late. 20 means that `watch` would have told you the next day. A late correction raises the number too.

Anybody can add a league, so one match can be in several lists, some of them abandoned. The command then asks for `--league`, and `next` shows which list was kept up to date.

## watch

Start it at most 30 minutes before kick-off. It looks once a minute (`--every`, 30 seconds at least, as OpenLigaDB asks), prints one JSON line for each event, and ends with the match. Ctrl-C stops it earlier.

| Event | Meaning | Your command |
|---|---|---|
| `goal` | a goal, with team, minute and scorer | runs once if it is your team's (`--both`: any goal) |
| `taken_back` | a goal is gone, after a video review or a typing mistake | does not run |
| `typed_in_again` | the same goal came back | does not run |
| `in_doubt` | nobody has typed anything in since kick-off, or for over 70 minutes. The score is unknown, which is not 0:0 | does not run |
| `lost`, `back` | OpenLigaDB does not answer, and answers again | goals from the gap run after `back` |
| `finished` | the final score, the goals counted and the calls used | does not run |

Goals from before the start do not count. If the end of the match never appears within four hours, the command fails and says that the score is unknown.

In `--run`, `{team}`, `{score}` and `{scorer}` are filled in. The command runs without a shell, in this folder, and is stopped after 60 seconds. `--delay 40` waits before it runs, so that the lamp does not spoil television that is behind.

## live

`score` is `null` while nobody has typed anything in, never `[0, 0]`. `doubt` says in words why a score may be behind.

## Limits

- Football is what this was made for. OpenLigaDB also has ice hockey, and other goal sports in the same form may work.
- No betting and no odds. The scores can be wrong or late, and OpenLigaDB asks not to use them where a mistake does harm.
- No paid source yet. football-data.org and API-Sports sell live scores, and their free plans are delayed or without live scores.

Data from OpenLigaDB (www.openligadb.de), licensed under [ODbL 1.0](https://www.openligadb.de/lizenz). Sources: [terms of use](https://www.openligadb.de/nutzungsbedingungen), [API](https://api.openligadb.de/), [football-data.org prices](https://www.football-data.org/pricing). Issue: [#4371](https://github.com/openonion/connectonion/issues/4371).
