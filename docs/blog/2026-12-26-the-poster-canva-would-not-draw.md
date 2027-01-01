# The poster Canva would not draw

*2026-12-26*

The plan for `co canva` had an example in it: `co canva create "Poster: ConnectOnion 2.0, one robot, dark background"`. An agent would describe the launch poster and Canva would make it.

Canva publishes the description of its API as a file, so we read what the create request accepts. It takes a text and the name of a design type. The list of names has two entries, `doc` and `presentation`.

So the command says so where an agent will see it, next to the option:

```
--type   Canva's API makes these two from words, and no posters
```

Posters still work from the other side. A person starts one in Canva, and `co canva export DAFVztcvd9z --output poster.png` brings it home.

The sign-in needed more care than the designs. Canva's access token lasts four hours, and the token that renews it can be used once. Two commands started together after four hours would both send the same one, and the second would be told that its sign-in is invalid. We built a server that behaves this way, checked its messages against Canva's own file, threw away the access token and started two searches at once. Now the second command waits for the first and uses the newer token. Both searches came back.

One more thing costs money. `create` spends the credits of the user's plan, and a slow answer invites a second try. When the wait is over, the command tells the agent to look with `co canva search` first.

`co canva` is experimental. If something fails, write to aaron@openonion.ai with the command and what it printed.
