# co router

Ask your own router who is online, and find out which step makes the internet slow. For UniFi, ASUS and OpenWrt.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co router status                   # up since, load, internet connected or not
co router clients                  # who is connected, wired or Wi-Fi, traffic
co router check                    # measures each step and names the slow one
co router check --line-mbps 100    # also says when the line is full
co router clients --provider asus  # when more than one router is set up
```

Everything is read-only: no restart, no blocking, no settings. Use it only with a router that you own or manage.

## Setup: ASUS and OpenWrt

`co router` uses your computer's own `ssh` and your key. It never asks for a password.

1. On the router's page, allow SSH and add your public key (`~/.ssh/id_ed25519.pub`). ASUS: Administration > System > Enable SSH, and choose **LAN only**. OpenWrt: System > Administration > SSH-Keys.
2. Run `ssh root@192.168.1.1` once yourself and accept the router's key. On ASUS the user is the name you sign in with.
3. Save the address:

```bash
co env set ROUTER_SSH root@192.168.1.1
```

Never open SSH or the router's page to the internet for this. `co router` accepts only an address on a private network, and `status` warns when ASUS has SSH set to LAN & WAN.

## Setup: UniFi

You need a console with Network 10.1.84 or later. Create a key in Network > Settings > Integrations, then:

```bash
co env set UNIFI_URL https://192.168.1.1
co env set UNIFI_API_KEY <key> --secret
co router status
```

A UniFi console signs its own certificate, so the first run stops before it sends the key and prints the certificate's SHA-256. Compare it with the one your browser shows for the console, then run the `co env set UNIFI_CERT ...` line it prints. From then on, only that certificate is accepted.

## What each router tells

| | UniFi | OpenWrt | ASUS |
|---|---|---|---|
| Who is connected | yes | yes | yes |
| Wi-Fi or wired | yes | yes | no |
| Traffic and signal of a device | no | Wi-Fi devices | no |
| Traffic of the line | yes | yes | yes |

`null` means that the router does not tell. ASUS publishes no API, so `co router` reads only the files that every Linux router has. UniFi's `clients` are returned as the console sends them.

A device that left a few minutes ago can still be in the list. No command shows which sites somebody visits.

## How `check` decides

It sends 20 small pings to the router and 10 from the router to `1.1.1.1` (from this computer with UniFi), and reads the traffic counters before and after. It takes about ten seconds.

| `slow_step` | When |
|---|---|
| this computer to the router | 10% of the pings are lost, or they take more than 30 ms |
| the line is full | the download is at 80% or more of `--line-mbps` |
| the router to the internet | 10% of the pings are lost, or they take more than 150 ms |
| `null` | none of these right now |

The first match wins, because weak Wi-Fi also makes everything after it look slow. A full line can still answer pings quickly, so give the speed you pay for with `--line-mbps`. Where `1.1.1.1` does not answer, choose another address: `co router check --to 223.5.5.5`.

It does not measure the top speed of the line. On a Mac, `networkQuality` does that; it uses a lot of data for some seconds.

Sources: [UniFi Network API](https://developer.ui.com/network/v11.1.61/gettingstarted), [ASUS on SSH](https://www.asus.com/support/faq/1048201/), [networkQuality](https://support.apple.com/en-au/101942). Issue: [#4343](https://github.com/openonion/connectonion/issues/4343).
