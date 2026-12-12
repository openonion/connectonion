# The file grep called "."

An agent was asked to check one file before editing it, so it called `grep` with
the file as `path`. The answer came back as a single line: `.`

That is a correct relative path. The file is the search root, and a search root
is relative to itself at `.`. For a directory search the same rule is right and
useful — `sub/a.md` says where the match sits — but here there was no directory
to be relative to, so the only thing the caller learned was the one thing it
already knew. In `content` mode the header read `.:` and in `count` mode
`.: 3 matches`. Three matches of what, in what file.

The agent did the reasonable thing with an answer that names nothing: it read the
whole file again and searched the text itself. The tool had worked; its report
had not.

The fix is one branch in the path helper: when the file being searched is the
search root, print it as the caller wrote it. A relative `today.md` stays
`today.md`, an absolute path stays absolute, and a directory search is
untouched.

We checked the old behaviour first, so the new test is a failing test rather
than a description of the new code: on the previous helper the same assertions
see `.` and `.: 2 matches`. Five cases now pin the output of a single-file
search in all three modes, including the relative path and the directory case
that must not change.

The lesson is not about `grep`. It is that a path printed for a reader is not the
same value as a path used for arithmetic. Dot is the right answer to "relative
to what?" and the wrong answer to "which file?". When the two questions
collapse into one expression, the reader loses.
