# Which question is still open?

Imagine choosing a version of a report. Before you pick one, REM asks if it can share the report. You decline, close the notebook and come back. Which question should you see?

An older import copied the permission question into the task. The decision went into a separate log. Reopening the task could show the permission question again, hiding the choice of report.

REM now checks the local log when a permission question reaches the front. A matching decision takes that question out of the way. If two answers disagree, the question stays visible. Reading the decision cannot share the report.

There was one more step to test. Choosing a version brought the list of questions down to zero, yet the task still said it was open. The code deciding when to finish the task had read the old question again. It now checks the same evidence as the list.

The [test for the last answer](../../tests/unit/test_task_records.py) follows both decisions. Stopping after the first would have missed the second bug.
