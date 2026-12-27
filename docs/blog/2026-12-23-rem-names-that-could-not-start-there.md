# Names that could not start there

*2026-12-23*

The memory graph links pages whose text names another page. For each page, REM tried
one long expression with every name in the notebook, at every position.

Most positions cannot start any name. REM now looks at the word starts on the page
first, keeps the names that could begin there, and runs the full expression with
only those. The expression still decides, so longer names win as before and the
privacy labels are kept.

We built the phone version of a notebook with about 1,000 pages before and after
this change and two related ones. It took 114 seconds of processor time before and
85 after.
