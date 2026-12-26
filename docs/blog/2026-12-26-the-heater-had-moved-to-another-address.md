# The heater had moved to another address

*2026-12-26*

"Turn off the heater, I left" is a good sentence to give an agent. `co plug` makes it one command for plugs from Shelly and plugs that run Tasmota. Both publish how to talk to them over the home network, so no cloud account is needed.

A plug doesn't know what is behind it, so you name it once:

```bash
co plug name heater 192.168.1.41 --heats
co plug off heater --yes
```

The first version saved the name and the address, and nothing else. An address at home is a loan, though. The router hands it out, and after a power cut it may give the same one to another plug. `co plug off heater` would then switch off whatever sits there now, a fridge for example, and report success.

So naming a plug now also saves its hardware address, and every command compares it before doing anything. We tried it with two pretend plugs written from Shelly's pages. We stopped the first and started the second at the same address. The command said that the address belongs to another plug, and the second one's log shows a question about its state and no order to switch.

Reading Tasmota's source gave us the second correction. Its answers say `"POWER": "ON"`, and we compared that word. An owner can rename the word, to `AN` in German for example, and a lamp that was on would have been reported as off. The status also carries a plain 1 or 0 that nobody can rename. We read that one.

Real plugs will know things that the pages don't say. `co plug` is experimental. If it misreads yours, write to aaron@openonion.ai with the command and what it printed.
