# Closing a question without answering

An owner may send a signed REM_WORK command with action `mark`, the current `task` and `revision`, and state `done` or `ignored`. Both actions remove the question from To Do. A prepared mail draft becomes skipped. The command leaves the source email alone and never invokes a Bot or sends mail.

The client should wait for the matching task, revision, state, status and accepted flag before removing a cached question. Save the returned `receipt` for Undo. Send the same task with state `open` and the receipt as `revision`. Undo requires the exact closing event to remain the latest event. Reload To Do to get the current question. If the response is missing or stale, refresh before trying again.

Run `python -m pytest -q tests/unit/test_rem_todo_marks.py` to check the owner gate, stale drafts, completion, ignore and reopening with temporary mail.
