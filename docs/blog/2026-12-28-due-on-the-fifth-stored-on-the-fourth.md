# Due on the fifth, stored on the fourth

`co todo` could create a Microsoft To Do task, but only with a title. An agent told "remind me to pay the rent on the 5th" had nowhere to put the 5th. And to answer "what do I have to do today?" it had to read each list and compare the dates itself.

Now there is `--due`, and one command that looks through every list:

```bash
co todo create <list-id> "Pay the rent" --due 2027-01-05 --yes
co todo today
```

The comparing is where it would have gone wrong. We made tasks in a temporary list and read them back. One was due on 5 January in Sydney. Microsoft returned `2027-01-04T13:00:00`, in UTC. It keeps midnight in the time zone of whoever wrote the date, and in UTC a Sydney midnight is still the day before. Read the date as it stands, and everything is due a day early.

So `create` sends the computer's own time zone, and `today` turns the answer back. There is one exception. A task stored at exactly midnight UTC was written as a plain date, so it is left alone. Otherwise New York would see it a day early.

We ran both commands with the clock in Sydney and in New York, with tasks due yesterday, today and tomorrow. Each time `today` showed the first two, on the right days.
