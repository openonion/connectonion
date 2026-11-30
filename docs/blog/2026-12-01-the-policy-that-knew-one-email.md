# The policy that knew one email

We built a policy for every person the notebook knows: a file beside their page that says which topics may go to them by themselves, which must ask first and which are never mentioned. The tests passed, the fixture screenshots looked finished, and the design had been argued over for days. Then we ran it on a copy of a real notebook, and the page for someone the owner has written to more than a hundred times said nothing at all.

The record behind the policy knew exactly one message the owner had ever sent. It had been built to learn from decisions made through the new gate, and on the first night no decision had been made yet. The night step proposed no topics because it had no evidence to propose from. No agent and no device had a page, because nobody had written one and the code waited for somebody to. Everything was correct, and the screen was empty.

The fix was to stop waiting for new evidence and read the old. The owner's own sent mail is already a record of what he chose to tell whom, so the night now reads it: about a thousand sends to nearly a hundred people on that copy. Those topics appear as "discussed", which is a weaker word than "allowed" on purpose. They show what the other person already knows, and they never make REM send anything. Only a choice the owner taps on the page does that.

The second run surprised us the other way. To suggest which projects are public, we had let the night read each project page for words like "open source". On the real copy it promptly suggested a project about building a browser from source as one of the owner's own public projects. We removed the rule. A project is now suggested only when code has asked the repository host and been told the repository is public, and it still does nothing until the owner confirms it once.

What is still unproven: the night step that writes policies and the reply writer's choice of topic have only been run against a scripted model. The rules that decide whether something leaves are code and are tested; the judgement that feeds them has not met a real model yet.
