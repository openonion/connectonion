# Nothing was firing

*2026-12-26*

"Is anything on fire?" is a good question for an agent, and Grafana has the answer. Its maker ships a command line program, `gcx`, with a filter for exactly this: list the alerts that are firing.

We set up a small Grafana with one alert on it: warn when nginx logs more than one error in an hour. We sent it two errors. A minute later the alert was firing, and `co grafana alerts` said so.

Then we stopped Loki, the database that holds the logs. After the next check the same command printed an empty list.

The errors were still there. Grafana could no longer count them, so it moved the alert out of "Alerting" into a state called "Error". The filter knows three states, firing, pending and inactive, and we asked for each of them. The alert was in none. An agent reading that would report that all is calm, at the moment the monitoring went blind.

So `co grafana alerts` no longer uses the filter. It reads every alert and sorts them itself, and the ones Grafana cannot check are always listed apart. With a second alert added and Loki stopped again:

```json
{"alerts": [], "cannot_check": [{"name": "nginx errors", "state": "Error"},
                                {"name": "nginx flood", "state": "Error"}], "alerts_in_all": 2}
```

Log searches had a smaller version of the same trap. Loki answers a label that does not exist with an empty list and no complaint. An empty answer from `co grafana logs` or `co datadog logs` now says that a wrong name looks like this too, and which command lists the real names.

`co sentry` and `co posthog` came in the same change, each through its maker's own program. All four are experimental. If one of them says all is calm when it is not, write to aaron@openonion.ai with the command and what it printed.
