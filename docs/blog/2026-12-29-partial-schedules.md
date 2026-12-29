# When crontab is missing

A Linux machine can run systemd timers without having a `crontab` command. In that setup, `co schedule machine` read the timers and then stopped at the missing command. The person looking for a job saw none of them.

The list now keeps the jobs each scheduler could read. A missing command or a timeout goes into `could_not_read` in the JSON output. Check that list before concluding a machine has no scheduled jobs.

Four offline tests simulate a missing command and a timeout for each of `systemctl` and `crontab`. A separate automation remains visible in all four cases.
