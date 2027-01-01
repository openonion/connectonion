# The free book that was not

*2026-12-26*

Ask an agent for "a free copy of Sherlock Holmes for my Kindle" and it has to know three libraries, each with its own search. `co books` asks all three and puts the same book in one row.

The plan had a simple rule. Project Gutenberg publishes a catalog of its books for programs. A book in the catalog is free, so save it.

Then we read the catalog. It has nine columns: number, type, date, title, language, authors, subjects, class and shelf. None of them is about rights. And book 5200, David Wyllie's translation of Kafka's *Metamorphosis*, has this on its page: "Copyrighted. Read the copyright notice inside this book for details." The translator lets Gutenberg give it away. That says nothing about who else may.

The Internet Archive had the same gap in another shape. We asked it for Sherlock Holmes texts that are not locked for lending. Of the first 12, only four carried a licence or a public domain note. The rest could be downloaded, and nobody said that they were free.

So `co books get` now opens the book's own record before it touches the file. It saves what the library itself marks as public domain or openly licensed. For everything else it says why it did not, and gives the page where a person can read or borrow the book.

```bash
co books search "sherlock holmes" --language en
co books get gutenberg:48320 --output ./books
```

It also says that the mark was decided under United States law. The same book may still be protected where you live.

`co books` is experimental. If it declines a book that is free, or finds the wrong one, write to aaron@openonion.ai with the command and what it printed.
