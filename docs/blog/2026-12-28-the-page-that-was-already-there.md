# The page that was already there

`co onenote` could write a new page, but it could not add a line to an old one. An agent keeping a log for a project had to start a page for every entry, and finding last week's page meant listing them all.

Two commands close that gap:

```bash
co onenote search "week 5"
co onenote append "Week 5" "One more result."
```

`search` looks at titles only. We tried Microsoft's search parameter for page text on a personal account and it answered 400, so the help says plainly that page text is not searched. The match ignores case, which Microsoft's own filter does not do unless you ask: the same word in lower case found nothing.

`append` puts the text at the end and leaves everything above it alone. If you give it a bare number from a list, it shows the page's title and asks first, because another list may have replaced the one you were looking at. And if Microsoft does not answer in time, it does not suggest running it again. The text may already be there, so it says to read the page first.

Testing on a real notebook turned up something else. Of thirteen pages we made through the API, eleven came back in the page list with an empty title, although the page itself had one. Search cannot find a page with no title. We left one of them alone to see if the title would arrive by itself, and after 31 minutes it had not.

Writing the title a second time fixes it, but not straight away: a new page answers "not found" for its first few seconds. So `create` now writes the title again and keeps trying for a short while. That makes it about six seconds slower. If the title still does not take, it says that the page exists and should not be created again.
