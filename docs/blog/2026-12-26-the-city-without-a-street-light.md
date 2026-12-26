# The city without a street light

*2026-12-26*

A street light can stay dark for weeks, because reporting it means finding the right office and the right form. Many cities share one open standard for such reports, Open311, so an agent could do it from a photo.

Our first example was a lamp in Boston. Then we read what Boston's server offers. The copy we could read had two types: "Street Outreach & Encampments" and "Other". No lamp. Bloomington, Indiana has a type called "Street Lights", and its description says to report outages to the power company. Cologne has four for street lighting, one of them for a lamp that burns all day.

So `co cityfix` has no list of its own and guesses nothing. It shows the city's types in the city's words, and the preview repeats what the city says about the one you picked.

```bash
co cityfix services --city cologne --search Leucht
co cityfix report lamp.jpg --city cologne --type 2.6.1 --text "The lamp at number 12 is dark."
```

The photo was the second surprise. The standard has a field for a link to a picture and none for the picture. `co` reads the position out of the photo, says that the photo stays here, and takes a link if you have one.

Before anything is sent, the preview looks for open reports of the same type within 100 metres. In our trial it found one 28 metres away.

Danger is still a phone call, and the help says so first.

`co cityfix` is experimental. If your city answers strangely, write to aaron@openonion.ai with its name and the command.
