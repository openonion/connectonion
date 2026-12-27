# Due Friday means Friday

`co trello` could create a card with a title and move it. It could not open a card, so an agent saw "Fix the invoice" and not the description that said which invoice. `co todoist` could list one project's tasks, but not answer "what is due today?".

```bash
co todoist today
co todoist create "Call the plumber" --due 2027-01-08 --yes
co trello read <card-id>
co trello create <list-id> "Fix the invoice" --description "The March one" --due 2027-01-08 --yes
co trello comment <card-id> "Sent to the client" --yes
```

`co todoist today` asks Todoist for tasks due today or overdue in every project, and leaves out the ones assigned to somebody else.

The due date needed care on Trello. Todoist keeps a day. Trello keeps a moment, and a date with no time is midnight in UTC, which is still Thursday evening in New York. So `--due 2027-01-08` is sent as the last minute of Friday the 8th where your computer is. Without `--yes` you see the exact time and nothing is created.

We built this from the published API descriptions and tested it against stand-in answers. Reading a card also ran against a public Trello board, which needs no account. The rest has not run on a real Trello or Todoist account yet.
