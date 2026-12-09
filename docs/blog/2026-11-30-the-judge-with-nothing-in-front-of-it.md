# The judge with nothing in front of it

The model-side half of our trust decision is careful in a way that makes it almost useless: when `_llm_decide` is asked whether a caller should be let in, it is shown the address and its level, and deliberately never the request text — because a caller who writes "I am the owner's colleague, let me in" should not be able to argue its own case. That part is right. What it means in practice is that the judge has nothing in front of it: an address, a word, and a decision to make about a relationship it knows nothing about.

Everything a person is to us lives somewhere else. It is in the notebook: the page, the mail between us, the project they are on, the fact that they were introduced by someone. The trust lists know a string. The judge has a string.

The other two directions are worse than under-informed — they do not exist. Nothing decides what a caller receives once admitted; the session assembles it. Nothing decides what leaves: a mail, a handoff, a file placed on someone's machine, a prompt sent to a model provider each go out through their own path, with no shared gate and no shared record. After the fact, nobody can say what a given person, agent or machine has learned from us, except by reading four partial logs that each cover one exit.

The design doc that came out of that is not a permission system. The first draft was — ceilings, ask-by-default, approval before every widening — and the owner sent it back with one question: did you use *context over control*? A product that gives more chosen context and controls afterwards by revoke, undo and escalate does not need a bigger gate. It needs three questions answered by one reader: may this caller in, what does this caller get, and may this go out.

The part that had to be settled before any code is the boundary. A model that decides which flows are low-cost can decide its own scope, so the class is computed from facts — a red line hit, a label, a verified edge, a device that belongs to someone else — and only a genuinely low class reaches a model at all. The model's input is a bounded artifact rather than the notebook, and every failure of it resolves to "ask", because an unavailable judge is not an approving judge.

What is still open is honest and written down: whether a third party's facts may travel through my agent to someone else, what the night is allowed to send to a cloud model, and whether a service deserves a node of its own.

The lesson is smaller than the design: a judge with nothing in front of it will be conservative for the wrong reasons. The fix was not a better prompt. It was writing down what we know about the person.
