# The email was on the disk. REM said it wasn't.

A page in REM cited an email. The email had been saved months earlier, one JSON file among several thousand. Tapping the citation opened nothing.

REM kept two things for every message: the file, and a row in an index built from a list of what the last scan had seen. A later scan covers a newer stretch of the mailbox and writes a new list. Older messages fell off it. Their files stayed, their rows did not, and the reader only looked at rows.

The first repair we considered was to look in the folder whenever the row was missing. It would have worked, and it would have left two answers to the question "do we have this email?"

So the message moved into the database instead. One row holds the headers and the body, and the index is now built from every row that exists. We tried the move on an invented notebook with 4,000 messages. The 5,281 old files took about 1.4 seconds to bring in. We then asked the old and new code the same questions, about people, companies, topics and 2,708 citations, and compared the answers. We also killed the process most of the way through. Nothing had been kept, and the next command finished the job.

The files are still there. REM leaves them alone, in both senses.

Something unplanned went away too. The day before, we had started copying cited emails into the index so that they would open quickly. On the test notebook that copy took 80 MB. With the original one lookup away, it takes none.
