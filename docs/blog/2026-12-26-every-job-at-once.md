# Every job at once

*2026-12-26*

Moving old cron jobs into `co schedule` looks like copying. Each line becomes an entry in `.co/schedule.yaml`, `co schedule check` says they are all valid, and the times are the ones that worked yesterday.

Do it at 12:31 and, within a minute, every job from that morning runs. All of them start together, for the second time that day. A job that rebuilds a file does no harm. A job that posts something has now posted it twice.

The documentation had promised the opposite: a new entry does not go back for times before it existed. The code kept that promise for yesterday and broke it for today. It could tell that an entry had never run, but it had no idea when the entry had arrived.

So the scheduler now writes that down. The first time it sees an entry with an `at` time, it saves the moment, and only later times count. An entry for 08:59 added at 12:31 first runs tomorrow at 08:59.

One case needed care. The file is read once a minute, so an entry written at 08:58:50 may first be seen at 08:59:10, ten seconds after its time. Counting from that moment would quietly skip a day. A new entry therefore counts from one minute before it was first seen.

Catching up still works. If the agent was down at 08:59, the run happens when it returns, once.

The same move exposed a second problem. Commands were stopped after ten minutes, with no way to ask for more. The workaround was a small script that started the real job and left, so the schedule recorded "done" while the job had barely begun. An entry can now say how long it needs:

```yaml
- name: long job
  at: "14:00"
  exec: "./round.sh"
  timeout: 2h
```

The recorded result is then the job's own. And if it is still running when its time comes round again, the scheduler sees that and does not start a second copy.
