# co cityfix

Tell a city about a broken street light, a pothole or a full bin, and see whether it was dealt with.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

**Danger is a phone call.** For a fallen power line, gas or a blocked road, call the emergency number and send nothing here. A report may wait for days.

```bash
co cityfix services --city cologne --search Leucht        # what the city takes, with a code for each type
co cityfix report lamp.jpg --city cologne --type 2.6.1 --text "The lamp at number 12 is dark. It has been out for a week."
co cityfix status 23259-2026 --city cologne
```

`report` prints a preview. The same command with `--yes` sends it.

## Cities

Cities offer this through [Open311](https://wiki.open311.org/GeoReport_v2/), an open standard. By name: `bloomington`, `boston`, `cologne`, `helsinki`, `zurich`. Any other city on the [public list](https://wiki.open311.org/GeoReport_v2/Servers/) works by its address:

```bash
co cityfix services --city https://city.example/open311/v2 --jurisdiction city.example
```

The server has to speak JSON over https. Some cities offer only XML, which `co` doesn't read.

**Read the city's list first.** Every city decides what it takes. Some have no type for street lights at all, and Bloomington's says to report them to the power company. `services` and the preview show the city's own words.

**Australia:** no Australian city is on the list. Most councils take reports through their own website or the Snap Send Solve app. An agent can write the text, and a person sends it there.

## Sending

Reading needs no key. For sending, ask the city for its Open311 key. `co` keeps one for each city and names the setting when it is missing, for example:

```bash
co env set OPEN311_KEY_SAGS_UNS_STADT_KOELN_DE <key> --secret
```

The preview shows:

- the type, and what the city says about it
- the position, where it came from, and a link to a map
- open reports of the same type within 100 metres, among those the city lists
- everything that will be sent, with the name on it

If the city asks its own questions for a type, `report` lists them with their choices. Answer with `--answer CODE=VALUE`.

`--first-name`, `--last-name` and `--email` are optional. Some cities refuse a report without them.

## The photo

The position is read from the photo, or given with `--at "50.94,6.96"`. **The photo itself is not sent.** Open311 has no place for a file, only for a link: `--photo-url` takes an https address that anyone can open. Before you publish a photo for that, remove faces and number plates.

## Afterwards

A report can't be taken back, and sending twice makes two. Some cities answer with a token first and number the report later. The `next` line of the answer has the right command for both.

Not included: XML-only cities, sending a photo file, several reports at once.

Sources: [Open311 GeoReport v2](https://wiki.open311.org/GeoReport_v2/), [its servers](https://wiki.open311.org/GeoReport_v2/Servers/), [Boston's notes](https://311.boston.gov/open311/docs), [addresses collected by rOpenGov](https://github.com/rOpenGov/r311/blob/main/inst/endpoints.json). Issue [#4402](https://github.com/openonion/connectonion/issues/4402).
