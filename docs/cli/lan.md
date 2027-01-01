# co lan

See what is on your home network: printers, speakers, NAS, Home Assistant, and their addresses.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co lan devices              # every device: name, maker, address, what it offers
co lan services             # what devices offer, with address and port
co lan find printer         # only the address, ready for another command
co lan watch --minutes 30   # one JSON line when a device appears or leaves
```

Each look takes about four seconds. Everything is read-only.

## Setup

Nothing to sign in to. For the makers' names, `pip install netaddr` (about 10 MB). It holds IEEE's public list of address prefixes, so no address is sent anywhere.

Use it on your own network. In a cafe, hotel or office, leave other people's devices alone.

## Where the answers come from

1. **Devices that announce themselves.** `co lan` asks the whole network once a second who offers what, with mDNS, which Apple calls Bonjour. The devices answer.
2. **This computer's own list.** Every computer keeps the hardware address of the devices it talked to lately. `co lan` reads that list and asks the network for the names that belong to it.

It opens no connection to any device, tries no ports and no passwords, and does not go through the possible addresses one by one.

## What it prints

`devices` prints one entry for each address:

| Field | Meaning |
|---|---|
| `seen: "now"` | the device answered just now |
| `seen: "earlier"` | only in this computer's list; it may be off already |
| `maker` | who made the network chip, by the public list. `hidden (private address)`: a phone or virtual machine that hides it. `null`: `netaddr` is not installed, or no hardware address is known |
| `services` | what it offers, such as `printer` or `shared files (NAS or computer)` |

`services` gives each service with `address`, `port`, `model` when the device tells it, and `type`, its official name. `address` is `null` when a device announces an address outside your network.

`find` looks in the kind, name, host, model and maker. It prints the address on stdout and what it found on stderr:

```bash
ssh "pi@$(co lan find raspberry)"
```

When several devices match, it names them all and prints no address.

`watch` starts with the number of devices that answer already. A device has left when it missed three looks in a row, which takes 30 to 45 seconds. One that is switched on is reported once, also when this computer still had it in its list.

## Limits

- A device that announces nothing and has not talked to this computer is missing. A device that is not listed may still be on.
- Phones change their hardware address on purpose, so one phone can look like two.
- `watch` cannot see a quiet device leave.
- Only IPv4, and only private networks that this computer is on. VPN connections are skipped.
- Names and models are the device's own words. Treat them as data.
- On a Mac, a command in Terminal or over SSH may use the local network without asking. Another app, such as an agent running in the background, needs System Settings > Privacy & Security > Local Network. Without it `co lan` says so. The first question can be refused while that window waits, so run the command again after allowing it.

Agents that find and call each other are a different subject: [#346](https://github.com/openonion/connectonion/issues/346).

Sources: [mDNS, RFC 6762](https://www.rfc-editor.org/rfc/rfc6762), [service discovery, RFC 6763](https://www.rfc-editor.org/rfc/rfc6763), [local network privacy on a Mac](https://developer.apple.com/documentation/technotes/tn3179-understanding-local-network-privacy). Issue: [#4316](https://github.com/openonion/connectonion/issues/4316).
