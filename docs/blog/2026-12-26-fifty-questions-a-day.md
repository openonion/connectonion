# Fifty questions a day

*2026-12-26*

BMW lets owners read their own car. The service is called CarData, and it answers 50 requests a day for an account, shared by every tool that uses it. An agent that looks at the battery every half hour would use up 48 of them.

`co bmw status` therefore keeps BMW's last answer on your computer and prints that, with its age. Only `--refresh` asks BMW again.

We wrote a pretend CarData from BMW's published specification and counted. The first status cost four requests before it showed anything: one for the list of cars, one to look for the list of readings that BMW wants on file, one to create that list, and one to read. Every refresh after that costs one. So the car and the list are kept too.

Then the pretend service ran out of requests, and the first version gave bad advice. BMW's list of errors has "API rate limit reached", but its specification names no HTTP 429, the usual number for that. It allows 400, 401, 403, 404, 500 and 503. Our stand-in answered 403, and `co` told the user that the account lacked permission. It now reads BMW's own words:

```
BMW said: API rate limit reached. Today's 50 requests are used up, by every tool on this BMW account
together. It starts again at 00:00 UTC. The last saved answer, next: co bmw status
```

A fresh answer can still hold an old reading. BMW puts a time on each one, the moment the car sent it, and a parked car sends little. So every reading in `co bmw status` carries its own `as_of`, and whatever the car never sent is listed by name.

`co bmw` works for BMW and MINI in Europe and is experimental. If it reads your car wrong, write to aaron@openonion.ai with the command and what it printed.
