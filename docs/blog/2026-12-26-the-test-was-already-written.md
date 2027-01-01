# The test was already written

How do you know that a judge judges well? You write down cases with the right answer and count. That is a second document beside the rules, and it goes stale, because nobody keeps it up while the rules change.

Our owner's rules live in one file. Some are hard to state without a case: "drafts may be shown early" is clear until somebody asks about the draft of a contract. So the file can hold examples now, a question and its right answer, and the Trust Agent reads them with the rules.

The same lines are the test. `co trust ask --examples` puts each question to the Trust Agent and counts.

It has to be done with care. An agent that has the example in front of it doesn't judge, it copies. So the one being tested is taken out of what it reads, and the others stay in.

The result has three numbers for what went wrong, because they aren't equally bad. If it asks the owner about something a rule settles, he loses ten seconds. If it says yes where he'd have said no, a mail has gone out. A score that adds the two would hide the one that matters.

We haven't got a score to show. The examples are the owner's to write, and the first real run is his.
