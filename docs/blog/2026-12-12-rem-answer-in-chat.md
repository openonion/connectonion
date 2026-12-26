# The Bot had the answer. The Task was still waiting.

A research Bot asked which computer to use. The owner answered in chat. The Bot used that choice in its recommendation. The owner clicked Done and reloaded the reader.

The thread said Done. The Bot still needed an answer.

We opened the Task history. Its last event was the question. The conversation had received the owner's words, but the reader had never said which question those words answered. The Done button had updated a separate thread record. Both screens could tell a plausible story about the same piece of work.

A tempting fix was to take the next message as the answer. Then we tried imagining two Tasks sharing one Bot. Which one gets a reply of “Tuesday”? And what if the second question asks for permission to send mail?

The reader now carries the Task id and a fingerprint of the displayed question with an explicit answer. A second click on an old copy cannot answer a newer question. Ordinary conversation stays possible while a decision is open.

That distinction changed the email design too. A Bot can ask for review by pointing at a prepared draft. The owner can see the recipients and edit the message where the question appears. We tried the first version on a phone. Chat scrolled straight to Send, leaving every address above the screen. Now it starts at the top of the review.

Our regression test follows one Task from delegation through an unrelated message, an answer, a duplicate attempt, Done and Undo. After reopening it, the answer is still in the history. The owner can resume the work without answering the same question twice.
