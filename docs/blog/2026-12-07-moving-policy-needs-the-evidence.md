---
description: An SQLite round trip can keep an evidence ID intact and still leave a question about the owner's actual choice.
tags: [REM, Design, SQLite]
---

# Moving a policy needs the evidence

The first concern about moving policy to SQLite was losing a decision. A
foreign key can tell us that an open rule points to a real row. It cannot tell
us that the owner chose this topic for this person. The same record contains
both past sends and explicit policy choices.

The preflight copies the bytes of the policy files and the ordered flow rows to
SQLite in memory, exports them, and reimports the export. It then counts exact
owner choices, observations, and open rules without evidence that binds the
same audience and topic. It also counts never terms carried solely in the
current compiled index, because dropping that index can otherwise drop a limit.

A fixture exercises an explicit choice, a past send, a mismatched topic and a
never term missing from the source files. All survive the round trip, and the
report makes the remaining cutover decisions visible without changing the
notebook.
