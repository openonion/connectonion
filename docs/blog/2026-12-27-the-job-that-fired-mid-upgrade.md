# The job that fired mid-upgrade

*2026-12-27*

On 22 November an upgrade broke partway on one Mac, and `co` was gone for 24 minutes. A REM turn was due in that window. It started, found no package, printed `No module named 'connectonion'` and was over. The next turn, after a reinstall by hand, ran fine.

We had already made our own upgrades safer: the new version is installed to one side, checked, and only then swapped in. We had also written a small guard for scheduled jobs. It covered the once-a-day jobs, and it asked whether the program file was there. On that Mac the file was there. Python had survived; the package inside it had not. And the job that crashed, REM's own, did not have the guard at all.

Every scheduled REM job now asks its Python the direct question: can you import ConnectOnion? If not, it writes one line to its log, asks again each minute, and starts when the answer is yes. After 30 minutes it gives up in one sentence and exits with an error, so a broken install still shows as a failed job.

```text
2026-12-27 11:40:13 ConnectOnion is missing or being upgraded; waiting up to 30 minutes for it
```

It waits instead of skipping because a nightly job has only a few slots, and a skipped one is work that does not happen that night.

Jobs that are already installed keep their old command. Run `co rem start` once to renew yours.
