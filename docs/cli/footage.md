# co footage

See what is on the memory card of a drone or action camera, and copy it to your computer sorted by day.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co footage scan /Volumes/CARD              # what is there, by day and place
co footage scan /Volumes/CARD --files      # the same, and every file
co footage show DJI_0042.MP4               # time, length, place, height, camera settings
co footage copy /Volumes/CARD --to ./trip --by day        # prints the plan
co footage copy /Volumes/CARD --to ./trip --by day --yes  # copies and compares
```

It reads ordinary files, so any brand works. DJI and GoPro get extra care, described below. Nothing leaves your computer.

## Setup

`co footage` needs [exiftool](https://exiftool.org), a free program that reads the facts inside photos and videos:

```bash
brew install exiftool                    # macOS
apt install libimage-exiftool-perl       # Debian, Ubuntu
```

## What copy does

- One folder for each day, such as `trip/2026-12-25/`. `--by month` makes one for each month. Files without a date go to `no-date`.
- Side files stay with their video: `.SRT` (position and height), `.LRF` and `.LRV` (small copies), `.THM` (a picture) and any other file of the same name. Files that belong to no video or photo are counted under `not_copied`.
- Every copy is read back and its SHA-256 compared with what came from the card. A copy that differs is thrown away and the command stops.
- The card is only read. Nothing is written, moved or deleted there.
- No file is ever replaced. When a different file already has the name, the plan lists it under `different_file_there` and leaves it.
- Cameras use names again. When two folders of the card both hold a `DJI_0001.MP4` for one day, the second becomes `DJI_0001-101MEDIA.MP4`, and so do its side files.
- After an interruption, run the same command again. Files with the same size and date as on the card are done; it goes on with the rest. Keep `--utc-offset` the same, because it can change a file's day.
- A disk that is too small is refused before the first file.
- A folder on the card that cannot be read stops the command, so its files are not forgotten. Do not erase the card before a copy says `copied` and `different_file_there` is empty.

## Which clock a time is from

Every time comes with `clock` and `time_from`, because cameras do not agree:

| `clock` | Meaning |
|---|---|
| `local` | The camera's own clock: a photo, a DJI `.SRT`, the date in a name such as `DJI_20240112072750_0360_D.MP4`, or a GoPro video |
| `utc` | Satellite time, or a GoPro whose clock ran on UTC |
| `utc-or-local` | The video's own date and nothing else. The MP4 standard says UTC, and some cameras write local time |

A video with an unclear clock can land one day off. If you know the time zone of the trip, add `--utc-offset +10:00`: it moves `utc` and `utc-or-local` times to local time and leaves the others alone.

GoPro videos also hold satellite time. `co footage` compares the two. When they are a time zone apart, the time is printed with that zone. When the camera's clock was wrong, the satellite time is used and `note` says what the camera believed.

A time that is not in the file is never guessed. The file's date on the disk is not used.

## Places and height

Places are rounded to about 100 m. `--exact` prints them as recorded. In `scan`, files within about a kilometre share one line.

`height_m` is the greatest height above take-off, in metres, from a DJI `.SRT` or photo. Some DJI models write only one `altitude` and do not say from where, so it is left out.

## Limits

- GoPro videos take about 15 seconds for each hour of footage, because the satellite time is spread through the file.
- Position inside newer DJI videos is read only from the `.SRT` or from the video's own place field. Turn on Video Subtitles in the DJI app to get `.SRT` files.
- It connects to no camera. Put the card in the computer, or give it any folder.

Issue: [#4225](https://github.com/openonion/connectonion/issues/4225). Sources: [what DJI files contain](https://isc.sans.edu/diary/31014), [DJI SRT samples](https://github.com/JuanIrache/DJI_SRT_Parser), [GoPro samples](https://github.com/gopro/gpmf-parser), [exiftool](https://exiftool.org).
