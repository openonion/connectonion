# Every unknown color is white

*2026-12-26*

An agent stops to ask whether it may send an email. The question can sit for an hour in a browser tab nobody is looking at. A lamp on the desk can turn red.

`co light follow light.desk` does that through Home Assistant: blue while the agent works, red while it waits for you, green when it is done.

We tried it on Home Assistant 2026.12.3 with its demo lamps. Red worked. Then we asked for `rouge`:

```bash
curl -X POST -H "Authorization: Bearer $HASS_TOKEN" -H "Content-Type: application/json" \
  -d '{"entity_id": "light.bed_light", "color_name": "rouge"}' "$HASS_URL/api/services/light/turn_on"
```

It answered 200 and switched the lamp to white. For a lamp whose color is the message, that is a wrong message with a receipt. `co light` now keeps its own short list of names, refuses the rest before it calls the house, and sends numbers.

The other half was the agent. It knew that a question was open, but its list of sessions did not say so, and that list carries every conversation. With four short sessions it was 16,491 bytes. A lamp asks every two seconds. So the agent has a second, small answer that says only which sessions run and which wait. For the same agent it was 123 bytes.

Then we ran one turn with a question in the middle. The lamp went blue, red, blue and green, and each time it changed within about two seconds. When we stopped the command, the lamp went back to the warm white it had before, at the same brightness. We also switched the whole house off during a turn. The agent finished its work and the lamp command said what was wrong.

`co light` is experimental. If your lamp shows the wrong thing, write to aaron@openonion.ai with its name in Home Assistant and what the command printed.
