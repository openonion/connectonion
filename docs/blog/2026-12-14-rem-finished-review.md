# A twenty-minute timeout in two minutes

We found two files in a stopped REM task. One held the reviewer's notes. The other held a verdict on ten citations. Both were written less than two minutes after the review started. The run log said it had timed out after twenty minutes.

The twenty minutes came from a setting. Nobody had measured twenty minutes. Once the reviewer finished, the command asked Codex to move the thread out of recent history. That request had its own ten-second timer. We could reproduce the message by making just that request run late.

The distinction matters most when a reviewer says a draft needs work. If the verdict reaches the writer, the writer can fix an unsupported sentence. If the verdict disappears, the notebook sets the whole page aside for another day. We now let the verdict through and report the delay separately. A thread may stay visible a little longer.

There was one more clock to consider. The notebook had already saved its place in the chat. Reading again started at the next message. The waiting page had a summary and a path to the originals, but the temporary folder at that path could disappear before the next attempt.

We made a test that deletes the working file before retrying. It checks the exact words the next reviewer can read. The retry now carries those messages with it. When the page passes, its citations keep the originals they need and the retry can go away.
