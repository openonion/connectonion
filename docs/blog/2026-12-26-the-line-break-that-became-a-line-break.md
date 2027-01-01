# The line break that became a line break

*2026-12-26*

An article is finished in a Markdown file. Getting it onto a WordPress site means pasting it, fixing the headings, uploading the pictures and linking them. `co wordpress draft article.md` does that and leaves a draft to look at.

The first try, on WordPress 7.2, looked finished. The headings, the Chinese paragraphs and both pictures were there. Then we compared the page with the file. The file wraps its lines, as many editors do, and the page broke every sentence at the same places.

In HTML, a line break inside a paragraph is only a space. WordPress remembers the days when people typed posts into a plain text box, so it turns that line break into a real one. The command now sends each paragraph as one line.

The table had a different problem. It was correct HTML, and it showed up as loose columns with no lines, because the theme draws lines only for tables made in WordPress's own block editor. So the command writes a table the way that editor does. The editor accepts it as its own.

The wrong password surprised us too. Asked for a list of drafts, WordPress answered `Invalid parameter(s): status`. Only an editor may ask for drafts, and somebody with a wrong password is a stranger. `co wordpress pages` now asks who it is first, and an agent reads that the password was refused.

One thing we could only write down: a picture is public the moment it is uploaded, while the article around it is still a draft. The help says so.

`co wordpress` is experimental. If your article comes out wrong, write to aaron@openonion.ai with the Markdown that did it.
