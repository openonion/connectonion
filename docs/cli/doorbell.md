# co doorbell

One line when someone rings, a picture of the door, and a list of what happened while you were out.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command, what it printed and the doorbell's model.

```bash
co doorbell devices                      # maker, model, and which events it announces
co doorbell watch                        # one line when someone rings or a parcel comes; runs until stopped
co doorbell watch --once --pictures      # ends at the first ring, with a picture
co doorbell events --since today         # what watch heard, and when it listened
co doorbell snapshot --out door.jpg      # what the doorbell sees now
```

## Which doorbells

Those that speak [ONVIF](https://www.onvif.org/), an open standard, on your home network. [Reolink](https://reolink.com/blog/onvif-doorbell-camera/) says so of its PoE and WiFi video doorbells; its battery model needs Reolink's Home Hub. `co doorbell devices` shows what yours announces: if `ring` is not in the list, it does not tell ONVIF about the button.

Not here: Ring. It has its own [developer platform](https://developer.amazon.com/docs/ring/get-started.html), which wants an identity check and a web address of your own. EZVIZ (萤石) is not here either. With Home Assistant, use [`co hass`](experimental-integrations.md#hass), which reaches many more.

## Setup

Switch ONVIF on in the doorbell's app and note the port. Then:

```bash
co env set DOORBELL_URL http://192.168.1.30:8000
co env set DOORBELL_USER admin
co env set DOORBELL_PASSWORD <password> --secret
```

The login is the doorbell's own, not that of the maker's cloud. It is sent only to that address, and nothing goes through the internet.

## What it prints

`watch` prints `{"time": "2026-12-26T16:30:12+11:00", "event": "ring"}`. The time is this computer's, because a doorbell's own clock can be wrong. Events are `ring`, `parcel`, `person` and `motion`. The last two are written down but not printed, because a street makes many of them. A lost connection is reported once, and `watch` keeps trying.

`events` gives `events` and `listened`, the spans in which `watch` was running and connected. ONVIF doorbells tell of a ring when it happens and keep no list, so nothing is known outside those spans. A summary of the day should say so. Run one `watch` at a time.

## The people at the door

A doorbell sees visitors, neighbours and people walking past.

- Pictures and the list stay on this computer, in `~/.co/doorbell`. `co doorbell` uploads nothing.
- `watch` takes pictures only with `--pictures`. It deletes them after a day, while it runs. A file from `snapshot` stays until you delete it. So does the list of events, which holds times and kinds and no pictures.
- When an agent opens a picture, its model sees the people in it.
- It never says who somebody is, and leaves out the doorbell's own face events.

It changes nothing on the doorbell and opens no lock.

Sources: [ONVIF's event service](https://www.onvif.org/ver10/events/wsdl/event.wsdl), and the event names in the [parser that Home Assistant uses](https://pypi.org/project/onvif-parsers/). Issue [#4354](https://github.com/openonion/connectonion/issues/4354).
