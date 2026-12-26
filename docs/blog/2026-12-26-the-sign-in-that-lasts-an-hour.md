# The sign-in that lasts an hour

*2026-12-26*

"Is the car locked?" is a good question for an agent, and Volvo publishes an API that can answer it. `co volvo` asks it, and can also lock the car or start its climate.

The issue behind this command said that an owner signs in again about every three months. Volvo's page on authorisation has a table that says when that is true. The sign-in page has a box called "Remember me". With it ticked, a sign-in survives 90 days without use. Without it, 60 minutes.

An agent that checks the car at night and again in the morning would find itself signed out every time. So `co volvo connect` says which box to tick before it prints the link, and the error for an ended sign-in names both numbers.

The same page changed the code in another way. Each renewal of a sign-in works once. We wrote a pretend Volvo that follows the published description, and gave its access tokens a life of five minutes. `co` renews a token when it has five minutes left, so asking for one before each request would have meant 12 renewals for a single status. Now a command fetches one token and uses it for everything.

Then came locking. When a door is open, Volvo answers the lock command with HTTP 200. The refusal is a word inside: `UNABLE_TO_LOCK_DOOR_OPEN`.

```
Not done: UNABLE_TO_LOCK_DOOR_OPEN. A door is open, so the car did not lock. co volvo status names it.
```

After a lock that worked, `co volvo` reads the lock back. We planned the same for the climate, and Volvo's API has no field that says whether it runs. The command says that too.

`co volvo` is experimental. If it gets your car wrong, write to aaron@openonion.ai with the command and what it printed.
