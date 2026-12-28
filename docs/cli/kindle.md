# co kindle

Make one book from articles you saved, and mail it to your own Kindle.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co kindle make monday.md friday.html --title "Week 52" --out week52.epub
co kindle send week52.epub            # shows the address, the sender and the size
co kindle send week52.epub --yes      # mails it
```

It is for your own reading. Save pages you could open yourself; `co` does not go around a paywall or a sign-in. There is one Kindle address and no mailing list.

## Setup

`make` needs nothing. For `send`:

1. Connect the mail account it goes from: `co auth google` or `co auth microsoft`.
2. Save your Kindle's own address: `co env set KINDLE_EMAIL <name>@kindle.com`. Amazon shows it under Content & Devices > Preferences > Personal Document Settings.
3. On the same Amazon page, add your mail address to the approved senders. Amazon wants the complete address, not only the part after the @.

## make

Articles go in the order you name them, and the book opens with a contents page. Everything happens on your computer and nothing is fetched.

| File | What is read |
|---|---|
| `.md`, `.markdown` | The text, tables included. `title`, `author`, `source` (or `url`), `published` and `lang` come from the lines between `---` at the top, as Obsidian Web Clipper writes them |
| `.html`, `.htm`, `.xhtml` | The page's `<article>`, or its main part, or all of it. Title, author, site, date and link come from the page's own tags, or from the comment that Chrome and SingleFile leave in a saved page |

Each article starts with its title, author, source, date and link, where the file has them.

**Pictures** go in when they are JPEG, PNG or GIF and lie beside the article, or inside the page itself. The others leave their description in the text, as a link if they are on the web. `left_out` in the answer names each one:

- `on the web, not fetched`: download it, point the article at the file and make the book again.
- `convert to JPEG or PNG first`: mostly WebP and SVG. Amazon lists neither as a format it takes, and its help says to remove SVG. On a Mac, `sips -s format jpeg a.webp --out a.jpg` converts one.
- `no such file`: the article names a file that is not there.

Scripts, menus, buttons, video, sound and tracking pixels are dropped.

**Check `characters`** in the answer. A long article with 300 characters was probably saved behind a paywall or before the page had loaded.

`--language` sets the book's language, such as `fr`. Without it, `co` uses what the first article says, or tells Chinese, Japanese and Korean from their script and calls the rest English. `--force` replaces a book that exists.

## send

`send` takes an EPUB, or any other file Amazon accepts by mail: PDF, Word, RTF, text, HTML, JPEG, PNG, GIF, BMP. `--mail outlook` picks the account when both are connected.

| Limit | Size |
|---|---|
| Outlook | 25 MB |
| Gmail | 25 MB |
| Amazon, by mail | 50 MB |

Amazon's page for sending from a browser takes 200 MB.

Sent does not mean delivered. From a sender it does not know, Amazon may first mail a request to confirm within 48 hours.

## A weekend book

An agent can collect what you saved during the week, write one line at the top of each Markdown file on why the piece is there, make the book on Friday and ask you before it sends it.

Not included: a cover picture, several Kindle addresses, and fetching articles or pictures.

Sources: [formats](https://digprjsurvey.amazon.com/csad/help/node/G5WYD9SAF7PGXRNA), [Send to Kindle by email](https://digprjsurvey.amazon.com/csad/help/node/G7NECT4B4ZWHQ8WV), [errors](https://digprjsurvey.amazon.com/csad/help/node/T48rsVm3gY7KeGkKUk), [EPUB 3.3](https://www.w3.org/TR/epub-33/). Issue: [#4367](https://github.com/openonion/connectonion/issues/4367).
