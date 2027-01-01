# The speaker that was still on the list

*2026-12-26*

`co hass` starts by asking for an address, and so do most commands for things at home. Finding that address means logging in to the router. `co lan find printer` prints it.

It has two sources. Printers, speakers and NAS boxes announce themselves when somebody asks the network. And every computer keeps a list of the devices it talked to lately. The announcements have names, and the list also knows devices that never announce anything.

We built a small home out of containers: a NAS, a Raspberry Pi, a printer, a speaker, and one quiet web server. Then `co lan watch` had to say when something appears or leaves, once.

We unplugged the speaker. `watch` noticed, and printed that a device with no name had left. The list still held the speaker's hardware address, and that nameless entry had replaced the full one.

We fixed that, unplugged the speaker again, and started `watch` before plugging it back in. This time it printed nothing at all. The speaker's address was still on the list from before, so to `watch` it had never been away.

So the list can no longer say that a device is on. An answer can. `devices` marks each entry as seen `now` or `earlier`, and `watch` treats a listed device that stays silent as absent:

```json
{"event": "appeared", "address": "192.168.77.5", "name": "客厅音箱", "maker": "Google, Inc."}
{"event": "left", "address": "192.168.77.5", "name": "客厅音箱", "maker": "Google, Inc."}
```

A device has left after three silent looks. In our run that took under 45 seconds.

`co lan` opens no connection to any device and tries no ports. The cost is that a quiet device can be missing, and the command says that whenever it finds nothing.

It is experimental. If it calls something by the wrong name, write to aaron@openonion.ai with what it printed.
