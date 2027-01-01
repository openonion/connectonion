# Reading the library changed it

*2026-12-26*

"Find last summer's beach photos and put the best ones in this folder." The pictures sit in Apple's Photos library, which has no command of its own. [osxphotos](https://github.com/RhetTbull/osxphotos) is a free tool that understands that library, and `co photos` asks it.

A photo library is something nobody wants touched, so we took a fingerprint of every file before and after reading. The osxphotos project keeps test libraries from many versions of macOS, and we used three.

The libraries from macOS 15 and 26 came out the same. The one from macOS 27 did not. We had asked for JSON, and with that osxphotos also looks up the captions that macOS 27 writes for pictures. It opened that small database for writing, and SQLite used the occasion to tidy up: it merged its log into the database and removed the log. No picture changed, and still a command that promises to read had written.

`co photos` now asks for each field by name and leaves the captions alone. The same check on the macOS 27 library shows two index files that SQLite uses while reading, and the databases are the same byte for byte.

Two smaller things came up on the way:

- A search from 28 September to 28 September found nothing, because osxphotos stops before the last day. A person who names a day means that day, so `co` adds it.
- On a computer without a library, osxphotos prints its help page and reports success. Our first search called that "nothing matches". It now says that there is no library.

```bash
co photos search --from 2026-07-01 --to 2026-07-31 --label beach --best -n 10
co photos export PHOTO_ID --out trip
```

`co photos` is experimental. If it misses a picture, write to aaron@openonion.ai with the command and your macOS version.
