# The same question with a different name

The Trust Agent answers an agent's questions from the owner's own rules, so that the owner is asked less. We ran it on a real Host with one rule: mail to Mira about the time of a review may be sent without asking. The agent asked "May I send Mira the time of the review?" and got its yes. Then it ran the command that sends the mail, and the owner's screen lit up: approve this?

It was the same question. The first time it came through `ask_user`, which goes to the Trust Agent. The second time it came through the approval a command needs, and that path didn't know the Trust Agent existed.

So the approval now takes the same way. Before the owner is asked whether a call may run, the whole call is put to the Trust Agent, every word of the mail included. If a rule covers it, it runs, and the rule is in the record. If a rule says no, the agent gets the rule. Otherwise the owner is asked as before.

We repeated the run with four mails. The one about the time went out and nobody was asked. The one with the marks of the whole class reached the owner, because no rule mentions marks. The one that said "please pay" reached him too, and no model was asked: money is always his. The one about a salary was refused by a line he had written about Mira.

That run also showed what it costs. While the model reads the rules, the owner isn't asked yet, so a question that will reach him anyway reaches him later. We cap the wait at a minute, and a Host without rules doesn't wait at all.
