# co steam

See the games you own on Steam, how long you played each, and which achievements are left.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co steam library --sort least-played      # every game, hours and last day played; also most-played, last-played, name
co steam recent                           # the last two weeks
co steam game "Hades"                     # one game: your hours, players now, news titles, store page
co steam achievements "Hades" -n 5        # how many you have, and the easiest ones left
```

Every command prints JSON and only reads. It buys, trades and sends nothing.

## Setup

1. Make a key at [steamcommunity.com/dev/apikey](https://steamcommunity.com/dev/apikey), signed in to your own account. The page asks for a domain name.
2. In Steam, click your name, then **Account details**. Your Steam ID is the 17-digit number under your name.

```bash
co env set STEAM_API_KEY <key> --secret
co env set STEAM_ID <number>
```

The key is sent in a header, so it is never part of an address.

## What the answers mean

- **`hours: 0.0`** is a game you own and never started, or closed within three minutes. `never_played` counts them.
- **`last_played: null`** means that Steam gave no day. `--sort last-played` puts these first, then the longest untouched.
- **`players_percent`** is the share of all players who have an achievement. `left` starts with the most common one, which is usually the easiest.
- **`how: "hidden until you unlock it"`** is an achievement whose description Steam keeps back.
- A name can be a part of the title. If it fits several games, the command lists them with their IDs. An exact title wins, so `Hades` never means Hades II.

The game list is saved on your computer for an hour, so sorting it does not ask Steam again. `--fresh` asks again. Steam allows 100,000 calls a day.

## When Steam gives no list

Steam answers a hidden game list with an empty reply and no error. `co steam` says so instead of printing an empty library, and does not save it. Check that `STEAM_ID` is the account that made the key. Otherwise set **Edit Profile > Privacy Settings > Game details** to Public in Steam. People also [report](https://developer.valvesoftware.com/wiki/Steam_Web_API/Feedback) empty replies for public profiles that went away after some hours.

A few new or unusual games ("Profile Features Limited" on their store page) can be missing from the list.

## What is not here

- **Prices and sales.** Valve's documented interface has no price. `co steam game` gives the store page, where the price is.
- **Friends.** Valve's terms allow reading a person's data only when that person asks. Your friends did not ask, so `co steam` reads your account alone.

Valve did not make or approve this command. Steam is a trademark of Valve Corporation.

Sources: [Steam Web API terms](https://steamcommunity.com/dev/apiterms), [IPlayerService](https://partner.steamgames.com/doc/webapi/IPlayerService), [ISteamUserStats](https://partner.steamgames.com/doc/webapi/ISteamUserStats), [IStoreService](https://partner.steamgames.com/doc/webapi/IStoreService), [sending the key](https://partner.steamgames.com/doc/webapi_overview/auth). Issue: [#4290](https://github.com/openonion/connectonion/issues/4290).
