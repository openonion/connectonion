# Forty-nine pictures and none for the Kindle

*2026-12-26*

Articles saved for later stay on the same bright screen as everything else. `co kindle` puts them into one book with a contents page and mails it to your Kindle.

An EPUB must be strict XHTML, and saved pages rarely are. So `co kindle make` does not repair a page. It writes the text out again using the few tags a book allows. We gave it 300 pages of documentation from Ubuntu packages, then 1,563 snippets from a test suite made to break HTML parsers. EPUBCheck, the validator from the W3C, found 0 errors in both books.

Then we tried a real newsletter: issue 300 of 科技爱好者周刊, a Chinese weekly about technology. The text came out right. Of its 49 pictures, 49 were WebP files on a web server. In the 126 issues from 300 on, 5,286 of 5,292 pictures are WebP.

Amazon's list of formats for Kindle has JPEG, PNG, GIF and BMP. WebP is missing, and the help page tells you to remove SVG.

Our first version answered with one entry for each picture, each repeating the same reason. The result ran for pages and hid the other articles. Now the answer groups the pictures by what would fix them: download it, convert it, or find the missing file. In the book, a picture that stayed out leaves its description and a link.

```json
"left_out": {"on the web, not fetched": ["https://cdn.beekka.com/blogimg/asset/202405/bg2024051501.webp"]}
```

`co kindle` never fetches a picture by itself, because a book about your reading should not tell each web server when you made it.

`co kindle` is experimental. If a page comes out wrong, write to aaron@openonion.ai with the command and what it printed.
