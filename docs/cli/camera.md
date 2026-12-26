# co camera

Set the camera on your USB cable, take a photo, start and stop a video, and copy the files over.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command, what it printed and the camera's model.

```bash
co camera devices                       # which camera, what it can do from here, battery, space left
co camera get iso shutter aperture      # values now, and the ones it accepts; without names, every name
co camera set iso 400                   # at once; prints the old value too
co camera photo --output test.jpg       # takes one photo and copies it here
co camera record start --limit 1800     # a video on the card; ends after 1800 seconds at the latest
co camera record stop
co camera files -n 20                   # the end of the card, numbered
co camera copy 12-15 --to clips
```

## Setup

```bash
brew install gphoto2        # macOS
sudo apt install gphoto2    # Debian, Ubuntu
```

Connect one camera with a USB cable that carries data and switch it on. In its USB menu choose PC remote, tethering or PTP, whatever the maker calls it.

`co camera` runs [gPhoto](https://gphoto.github.io/)'s program `gphoto2`, which knows Canon, Nikon, Sony, Panasonic, Fujifilm, Olympus and many more. How much works differs by model, so `devices` says whether this one takes photos and videos from here.

**On a Mac**, the system may hold the camera for its own photo import. `co camera` then says so. Quit Photos, Image Capture and the maker's app, then run `killall ptpcamerad` and your command right after it, because macOS starts that process again.

## What acts at once

`photo` always saves the picture in the folder you name. Whether it is on the card too is a setting of the camera: Canon, Nikon and Panasonic models start with `Internal RAM`, which leaves nothing on the card. Change it once with `co camera set capturetarget "Memory card"`; gPhoto remembers it.

`set`, `photo`, `record start` and `record stop` act without a preview. Nothing on the card is deleted, formatted or replaced, and no file on the computer is replaced.

`set` accepts only a value the camera offers. gphoto2 itself reads a number it does not know as a place in the list of choices, so its `5` can become f/5.6. `co camera set aperture 5` means f/5, or an error.

## Video

| Brand | What gPhoto's notes say |
|---|---|
| Canon EOS | about the 7D and later; turn the dial to video first |
| Nikon | about the D7000 and later |
| Sony, Panasonic | there is a setting for it, on some models |

The video is saved on the camera's card. While it runs, the camera answers no other command. It ends on `record stop`, or by itself after `--limit` seconds (600 unless you give another number). If the cable comes loose, look at the camera: it may record on. Recording works from macOS and Linux.

## The people in the pictures

- Photos go into the folder you name, videos stay on the card. `co camera` uploads nothing.
- When an agent opens a picture, its model sees the people in it. `files` and `copy` open nothing.
- A video also records sound. Tell the people in front of the camera.

## Limits

One camera at a time. No live picture, no deleting.

Sources: [remote control by model](https://gphoto.sourceforge.io/doc/remote/), [questions and answers](https://gphoto.sourceforge.io/doc/faq/), [supported cameras](https://gphoto.github.io/proj/libgphoto2/support/). Issue [#4345](https://github.com/openonion/connectonion/issues/4345).
