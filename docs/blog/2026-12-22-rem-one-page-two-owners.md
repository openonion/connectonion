# One page, two owners

REM keeps a page about each person you deal with. The page was a Markdown file, and the file was the page. You could open it in any editor. So could everything else.

That was the appeal and the trouble. A nightly run would prepare an update from the page it had read. If the file changed before the update landed, REM had to notice and refuse its own work. Around the files grew a list of small rules: which ones to skip, when a time stamp counts as an edit, what to do when a page and the index beside it disagree.

People pages now live in a database, `notebook.db`. REM saves the page there first and then writes the Markdown file, in the same folder as before. The file is a copy. It opens in the same editor and turns up in the same search, but it is read-only.

There is a cost, and we would rather say it than have you find it. If you used to fix a page by editing its file, that no longer does anything. Projects and the other pages are still files for now.

We tried the move on invented notebooks. With 3,000 people pages it takes about two seconds, once. We killed it six times at random moments with 4,000 pages. Every file was still exactly what it had been, and the next run started over and finished. Then the awkward cases. When we pretended the disk was full, the page was saved and its copy was written later. A file that cannot be read as text stays where it is, and REM names it.

The part we changed our minds about was new files. The strict rule would be to ignore anything in that folder that REM did not write. But when REM archives the wrong person, our own guide says to move the file back. So a file for a page REM does not have still becomes a page. Editing a copy does nothing, and putting back a page works.
