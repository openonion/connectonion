---
description: How a notebook copy proved that Task history, the summary and a change journal can move to SQLite and still round-trip as ordinary Markdown.
tags: [REM, Design, SQLite]
---

# One Task transaction

The instruction was simple: validate small changes at the command line and keep the notebook in SQLite. The first useful test was a question that had already been asked. If a migration forgot its source or changed its question number, a later device scan could ask it again even though the old task was right there.

The existing Markdown format already knew how to reconstruct a Task from its history. We kept that rule. A change writes the event, the current summary and the journal as one transaction. On a retry, the same event is already present. On failure, there is no new event to rediscover and no summary left one step ahead of its history.

We could have added Tasks to the database REM already uses for searches. The index builder is deliberately allowed to delete that file and rebuild it when its schema changes. Task history needs a different promise. The preview creates `notebook.db` only on explicit migration. A Task then has one live store, and its original Markdown stays behind as the pre-import snapshot.

We tried it on a private copy of the owner's notebook. Its legacy records yielded 375 Tasks and 437 changes. A second import added nothing. Exporting the Tasks, importing them again and exporting once more produced the same bytes. The SQLite backup replayed to the same state. Tests also forced a transaction to fail between changes and checked that the result still looked exactly as it did before.

Task records are the small part we can check this way now. Policy has a harder equivalence test: each flow must come to the same decision after it moves, including why it asked or held something. [Storage design](https://github.com/openonion/connectonion/issues/3662)
