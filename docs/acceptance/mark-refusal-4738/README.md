# When the Host refuses a task change · #4738

An intercepted Host returns 403 for an attempted completion. No customer data or outgoing mail. Both images in each row show the list after the final answer.

| Chrome | Before | After |
| --- | --- | --- |
| 390 | ![Stale mark](before-390.png) | ![Restored row](after-390.png) |
| 1440 | ![Stale mark](before-1440.png) | ![Restored row](after-1440.png) |

The affected row loses the false check and strike-through. Its status reads “Not saved”. If the reader has already advanced, a link leads back to the item without resending the old decision. Refused Undo restores the confirmed completion. Busy responses keep the local decision pending. A final refusal during reconnect rolls back that decision.

    CO_REM_BROWSER_TEST=1 python -m pytest tests/e2e/cli/test_rem_reader_design_browser.py -k 'refused_in_place or refused_undo_keeps or busy_then_refused or newer_mark_wins'
    python -m pytest tests/unit/test_rem_reader_threads.py
