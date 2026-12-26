# The file that answered a question with nothing

`read_file` takes an offset so an agent can page through a long log without spending its whole window on it. That is also the tool you reach for when a file is too long to read once, which means the offsets an agent picks are guesses, and some of them will be wrong.

A wrong offset used to be invisible. On a five-line file, `read_file(path, offset=99)` returned the empty string. So did `read_file(path)` on a file that genuinely had no content. The two answers were the same value, so the agent had no way to tell which one it had been handed. Reading an empty file is harmless. The other one is not: an agent that asked for line 99 and got nothing back has been told, in the only vocabulary this tool has, that there is nothing there to read — and the next thing an agent does with a file it believes to be empty is write over it.

A negative `limit` failed louder and made less sense. `read_file(path, offset=2, limit=-1)` sliced to nothing and then appended `... (5 more lines)`: an offer of content that was never printed, counted from the wrong end of the file.

Both were arithmetic that ran off the end of the list and then reported the result as if it were a reading. The successful paths are untouched. The two impossible ones now say why: an offset past the last line is a failure naming the offset and the line count, and a negative limit is rejected instead of sliced.

Zero lines stays a real answer. An empty file returns the empty string, and so does `offset=1` on that file, because there genuinely is nothing to read and nothing wrong with the request. Only a range that cannot select anything is an error.

What is unproven: the failure now reaches the model as text. Whether a model reads "offset 99 is past the end of five.txt, which has 5 lines" and retries from the top instead of concluding the file is short is not something a unit test can answer. The tests pin what the tool says back; the recovery is still the model's job.
