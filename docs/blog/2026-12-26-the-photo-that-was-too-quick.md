# The photo that was too quick

*2026-12-26*

GoPro publishes how its cameras listen. Connect one with a USB cable and it answers web requests at an address made from the last three digits of its serial number. One request opens the shutter, another lists the card.

The answer to "take a photo" comes back at once and empty. It means the camera heard you. The photo comes later, so a program has to watch for it. The camera has a flag for this, called encoding, which is up while it saves.

We built a small stand-in from GoPro's own description of the interface. To check it, we let GoPro's official Python package drive it. The package asked for a photo and then waited for the flag to go up. It looked every 2 seconds. Our stand-in held the flag up for 1.2 seconds, between two looks, and the package was still waiting a minute later. With a look every 0.2 seconds it got its photo.

A real camera may well keep its flag up longer. We cannot know for every model and every setting, so `co gopro` does not depend on catching it. It reads the list of files before the shutter opens, and afterwards waits until the camera is idle and the list has a new name.

```bash
co gopro photo --output shot.jpg
```

Recording is the other way round. There the flag has to stay up, so `co gopro record start` returns only once it has seen it. If ten seconds pass without it, the command says that nothing is being recorded.

`co gopro` is experimental. If it waits for something that already happened, write to aaron@openonion.ai with the command and your camera's model.
