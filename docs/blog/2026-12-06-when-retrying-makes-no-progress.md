# When retrying makes no progress

In the morning, REM had failed 33 times. The last error pointed to a missing
session page. We expected to find a failed import. Instead, the page was in
the archive, exactly where the new importer had put it.

The importer had recognised several runs of one scheduled job and folded
them into a single page. It updated the session index and archived the
duplicates. But a round already under way had saved those old page paths.
The summary step tried the first path and stopped before saving any
progress. Its next attempt read the same queue and repeated the error.

We could have thrown out the round when the importer changed. That would
have discarded the progress made on every page in the round. The smaller
repair is to check a summary candidate against the current session index
and active pages just before using it. A retired candidate falls out of the
queue, and the next valid candidate can run. If a page was replaced,
the next round's normal scan can pick up the replacement.

We tested the failure by putting an archived page at the head of a saved
queue with a valid page behind it. The regression check asks which task the
worker offers. Seeing the valid summary is the evidence of recovery. A
counter that says the worker tried again would have passed on the bad build.

A resumed queue is a promise to finish useful work on the data available
when it resumes. We could extend that check to a shared task mechanism if
other stages start failing on retired records. For this case the session
index already had the necessary information, so the summary step checks
it before preparing a task.
