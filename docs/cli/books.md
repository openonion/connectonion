# co books

Find a book that is free to read in three libraries at once, and save it as an EPUB.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co books search "sherlock holmes" --language en       # title, author, year, and which libraries have it
co books show gutenberg:48320                         # what the library says about its rights, and its files
co books get gutenberg:48320 --output ./books         # save it as an EPUB; --format txt or pdf
```

Every command prints JSON. No account and no key.

## The three libraries

| Library | What `co books` asks it | What it is good for |
|---|---|---|
| [Project Gutenberg](https://www.gutenberg.org/) | its catalog file, kept on your computer for a week, and one book's record | clean EPUBs, checked by people |
| [Internet Archive](https://archive.org/) | its search and one item's record | scans of old editions, as EPUB, PDF or text made by a machine |
| [Open Library](https://openlibrary.org/) | its search | the year, the number of editions, and whether a newer book can be borrowed |

The same book from different libraries is one row. Titles are compared without a leading "the", without a subtitle, and with the author's last name, so a very different title stays a row of its own.

`copies` holds the IDs for `show` and `get`. When it is empty, no copy to keep was found. `open_library.access` then says `borrowable` or `no_ebook`, and `open_library.page` is where to borrow or read the book.

## What get saves, and what it does not

`get` reads the book's own record first and saves only what the library itself marks:

- **Gutenberg:** "Public domain in the USA". Some of its books are in copyright and given away with permission, such as one translation of Kafka's *Metamorphosis*. Its catalog does not say which, so `search` lists them and `get` declines, with the link to read them.
- **Internet Archive:** marked `NOT_IN_COPYRIGHT` by the library that scanned it, or under a Creative Commons licence or public domain mark. The licence is what the uploader wrote, and the answer says so. A file that anyone can download but nobody marked is not saved.
- **Lent books** are not saved. The answer gives the page to borrow them on.

**Copyright differs by country.** Gutenberg and the scanning libraries go by United States law, and each answer says so. A book can be free there and protected where you live.

A book that is already in the folder is not downloaded again (`"already_there": true`).

## Being a good guest

- Gutenberg's website is for people and blocks programs. `co books` uses the mirror that Gutenberg runs, gutenberg.pglaf.org.
- One search asks each library once. The same search again on the same day asks nobody.
- `co books` names itself and aaron@openonion.ai in every request, as Open Library and the Internet Archive ask. Open Library allows 3 requests a second then, and asks programs not to download in bulk or to run a busy commercial service on it.
- If a library does not answer, the others still do, and `notes` says which is missing.

`--language` takes en, fr, de, es, it, pt, nl, fi, sv, la, ru, zh or ja.

Sending the book to a Kindle is a separate step: mail the EPUB to your Kindle's address. Papers are in [co arxiv](https://github.com/openonion/connectonion/issues/4083), when that is ready.

Sources: [Gutenberg on programs](https://gutenberg.org/policy/robot_access.html), [its catalogs](https://www.gutenberg.org/ebooks/offline_catalogs.html) and [mirrors](https://www.gutenberg.org/dirs/MIRRORS.ALL), [Internet Archive on automated access](https://archive.org/developers/bots.html), [Open Library API](https://openlibrary.org/developers/api). Issue: [#4302](https://github.com/openonion/connectonion/issues/4302).
