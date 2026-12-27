# Six calls a day

*2026-12-27*

`co rem config --help` said a notebook may make 6 model calls a day, and that one call may take 600 seconds. A new notebook really gets 200 calls and 1,200 seconds.

Both numbers were true once. They moved in the code as real nights showed they were too small, and the comment beside each default says why. The help page is a separate file that nobody has to open when a default moves, so it kept the old ones. An issue pointed it out in September, when the real limit was 30.

The help now says:

```text
limits.runner_calls_per_day    200: model calls a day; translation is not counted
limits.timeout_seconds         1200: how long one model turn may take
```

Correcting a number by hand only resets the clock, so a test now reads every `limits.` line in the help that names a number and compares it with the default. The other seven were already right.
