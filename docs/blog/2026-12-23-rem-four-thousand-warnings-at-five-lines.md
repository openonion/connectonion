# Four thousand warnings at five lines

*2026-12-23*

Running REM's tests on Python 3.14 printed 4,653 warnings. Reading them all would
have taken an afternoon. Counting them by line took a second: they came from five.

Each one split a string and passed the maximum number of splits by position. New
Python versions want that number named, `maxsplit=1`, because by position it is
easily mixed up with the flags. The five lines now name it, and still split at
the first separator only.

The number of warnings said how often the lines ran. The number of places said
how much work it was.
