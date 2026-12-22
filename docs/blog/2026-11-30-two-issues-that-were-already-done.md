# Two issues that were already done

Two issues on the list for this release asked for changes to the Knowledge place in the REM reader. One said Knowledge should open on the graph, with the entries list one click away. The other said there should be one Knowledge place, and the old "All records" line should leave the rail.

We planned a branch for each. Before writing anything, we opened the reader on an invented notebook and walked through both issues line by line.

Knowledge opened on the graph. With nothing linked, it fell back to the entries list. The named views still opened. A click on a mark opened its record. The rail had no "All records". The inventory of what had only been reachable through it was already written down in the docs.

Both issues had been built, by other work, on the way to something else. Nobody had gone back to say so.

That left an awkward question about what to ship. A pull request with no change looks like nothing happened. Closing the issues ourselves would claim more than we knew, because each has a part that code cannot settle. The first asks a designer to decide how the graph should behave on a phone. That decision has not been made.

So the pull request is the audit, and one repair found while doing it. A browser test for the graph looked for a project record's local graph in the reading column. An earlier change had moved that graph to the side column, and the test had not followed. It now looks where the graph is.

Running the graph tests turned up one more failure: a phone test in which a link in a person's local graph lacks its label. We ran the same test on the untouched main branch, twice, and it failed the same way both times. It is not caused by this work and is not fixed here. It is named in the pull request so the next person does not have to rediscover it.

The lesson is about what counts as progress. Checking that work is done is work, and it has a result worth recording even when the result is "nothing to build". The other choice was to write code for a requirement that was already met.

Neither issue is closed by this. What is left on each is a review by a person, and the pull request says which one.

What ran: 32 browser tests across the graph and the Knowledge place; 31 passed, and the one failure is the one described above.
