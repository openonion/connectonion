# co photobook

From two hundred holiday photos to a PDF that a photo book printer accepts.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co photobook pick ./japan --count 40 --out picks                    # suggests 40, copied into picks/
co photobook layout picks --title "Japan 2026" --out book.pdf       # the book as one PDF
```

Nothing to set up, and nothing leaves this computer. The photos themselves are never changed.

## Choosing

`pick` reads JPG, PNG and WebP photos in the folder and its subfolders. It leaves out:

- photos much less sharp than the rest of the folder
- photos under 1000 pixels on the long side
- doubles: of several pictures of the same scene it keeps the sharpest

If more than `--count` are left, it divides them by date and takes the sharpest of each part, so every day has its place.

This is a suggestion. A program can't see which photo matters. Look at the two overview pictures, `picks-chosen.jpg` and `picks-left-out.jpg`, then add and remove files in `picks/`. The answer names every photo that was left out, with the reason.

iPhone photos in HEIC format are listed as not readable. Export them as JPG, or convert them on a Mac:

```bash
sips -s format jpeg *.HEIC --out jpg
```

## The book

`layout` puts one photo on each page, in the order they were taken. The photo is shown whole, with a white edge, so nothing is cut off. The first page is the front cover with the title, the last one a white back cover.

| Option | What it does |
|---|---|
| `--size` | `square` (210 x 210 mm, the default), `a4`, `a4-landscape`, `a5`, `a5-landscape` |
| `--cover 007-IMG_2041.jpg` | the photo on the cover |
| `--captions captions.json` | one line under a photo: `{"007-IMG_2041.jpg": "The first morning"}` |
| `--font FILE` | a font file, needed for a title or caption in Chinese and other scripts |

A character that the font doesn't have is refused, because it would print as an empty box.

The answer says:

- `pages`: always an even number. A white page is added when needed.
- `fits`: the bindings that take this number of pages at Prodigi, softcover (20 to 300) and hardcover (24 to 300).
- `coarse`: photos with fewer than 150 dots per inch on their page.

## Ordering

`co` doesn't order the book. Upload the PDF at a printer, for example in [Prodigi's](https://www.prodigi.com) dashboard, and check the price with postage there. Prodigi prints books in Australia, the EU, Mexico, the UK and the US.

**Look at every page first.** A printed book is not taken back for a typing mistake.

Other printers have their own rules for the cover, the edge and the number of pages. Compare them with this file before you order.

Sources: [Prodigi's guide for photo books](https://www.prodigi.com/blog/photo-books-technical-guide), [file set up and sizes](https://support.prodigi.com/hc/en-us/articles/17150417510940), [hardcover photo book](https://www.prodigi.com/download/product-range/Prodigi%20Hardcover%20photo%20book.pdf). Issue [#4400](https://github.com/openonion/connectonion/issues/4400).
