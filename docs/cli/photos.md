# co photos

Find pictures and videos in the Apple Photos library on this Mac, and copy the ones you want to a folder.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co photos albums
co photos search --from 2026-07-01 --to 2026-07-31 --person "Mum"
co photos search --label beach --place bondi --best -n 10    # Apple's quality score, best first
co photos show PHOTO_ID                                      # date, place, people, albums
co photos export PHOTO_ID PHOTO_ID --out trip                # copies; the library stays as it is
```

## Setup

`co photos` asks [osxphotos](https://github.com/RhetTbull/osxphotos), a free tool (MIT licence) that is not made by Apple. Install it yourself:

```bash
uv tool install --python 3.12 osxphotos
```

macOS keeps the library closed to other apps. A person opens it once in System Settings > Privacy & Security > Full Disk Access: turn on the app that runs `co` (Terminal, iTerm, your editor), then quit and reopen that app.

## Searching

- All options have to match. `--from` and `--to` are days, and both count in full.
- `--person` and `--album` take the complete name. An album inside a folder is `Folder/Album`, as `co photos albums` shows it. `--place` takes part of a name.
- `--label` is what Apple's own picture analysis saw, such as `Beach` or `Dog`, in the language of the Mac.
- `--best` sorts by the quality score that Photos keeps for each picture, from 0 to 1.
- A large library takes minutes, because osxphotos reads all of it each time.

## What is private

`search` prints an ID, a date, a file name and the score. People, places and albums appear only in `show`. Pictures in the Hidden album are never found, shown or copied. `co` uploads nothing, but an agent that opens a copied picture sends it to its own model.

## Exporting

A copy looks as the picture looks in Photos, with its edits. `--original` gives it as it was taken. No file is replaced: a second `IMG_0001` gets a piece of its ID in the name.

With "Optimize Mac Storage" on, many full pictures are only in iCloud. `search` marks them `"on_this_mac": false`, and `export` names the ones it could not copy.

## Limits

- osxphotos reads the library's own database, so a macOS update can break it. Its authors say that macOS 26 is not fully supported and that shared albums cannot be read there.
- Not included: anything that changes the library, the video half of a Live Photo, the RAW half of a RAW + JPEG pair, and downloads from iCloud.

Sources: [osxphotos](https://github.com/RhetTbull/osxphotos), [its documentation](https://rhettbull.github.io/osxphotos/). Issue [#4215](https://github.com/openonion/connectonion/issues/4215).
