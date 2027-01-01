# co dashcam

Find a moment in a dashcam's many short files, look at it, and cut it out. For any brand whose card holds ordinary video files.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co dashcam list /Volumes/DASHCAM --from "2026-12-25 18:00"
co dashcam copy /Volumes/DASHCAM --from 18:20 --to 18:40 --out ./drive
co dashcam find ./drive                                   # where something happened, the strongest first
co dashcam look ./drive/20261225_182612_F.mp4 --at 00:59  # six pictures around that moment, on one sheet
co dashcam clip ./drive/20261225_182612_F.mp4 --at 00:59 --before 10 --after 20
```

## Setup

Take the card out of the camera and put it in the computer. There is no sign-in. Two free programs do the reading:

```bash
brew install ffmpeg exiftool                      # macOS
sudo apt install ffmpeg libimage-exiftool-perl    # Linux
```

Without exiftool everything works except the search for braking.

## Times

Most cameras put the start of a recording in its name, and `co dashcam` reads it there (`time_from: name`). When the name has no date, it takes the file's own date as the end of the recording and counts back (`time_from: file date`).

Both are the camera's own clock. Many are an hour off after the clocks change, or were never set. Compare one with something you know, such as when you parked.

`18:20` alone means that time on the last day in the folder.

## What `find` looks for

- **Hard braking**, from the satellite speed that many cameras store inside the video. 3 m/s² or more over about two seconds counts. An ordinary stop at a light stays below that. The speed is followed from one file into the next.
- **A sudden loud sound**, such as a horn or a bang: 12 decibels or more above the usual sound of the same file.
- **Files the camera protected itself**, in a folder such as `Event`, `EMR` or `RO`. Moments in them rank higher, and the files are listed.

`find` knows where, never what. "A car cuts in front of me" is for the agent to judge: it opens each moment with `look`, which prints the path of the sheet so that the agent sees it. A car that cut in while nobody braked or honked is not in the list. For that, go through the minutes in question with `look --step 10`, one sheet a minute.

## Clips

A camera starts a new file every minute or so. When a moment runs over the end of one, `clip` goes on into the next file of the same camera. The video is not compressed again, so a clip can start a second or two early, at the nearest full picture.

Keep the original files. An insurer or the police may ask for them, and they hold the position and speed, which a clip does not.

## Other people

- The video stays on this computer. A sheet from `look` goes to the model that looks at it, and it can show faces and number plates.
- `clip` does not blur anything. Look at a clip before you share it.
- `co dashcam` only reads the card. It never deletes, renames or formats, and it never replaces a file.

Not included: reading a camera over its own Wi-Fi, blurring faces and plates, and live view.

Sources: [exiftool's list of cameras with speed or position inside the video](https://exiftool.org/TagNames/QuickTime.html#Stream), [ffmpeg's concat format](https://ffmpeg.org/ffmpeg-formats.html#concat-1). Issue [#4379](https://github.com/openonion/connectonion/issues/4379).
