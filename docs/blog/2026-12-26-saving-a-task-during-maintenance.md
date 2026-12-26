# Saving a task during maintenance

Someone presses Save while REM is finishing a write. The old command could give up before the writer released the notebook. Retrying the entire command would be risky for a task already handed to a Bot. The second attempt might send it twice.

The command now waits up to three seconds to acquire the lock before doing the work. The test holds the notebook open, starts a task on another thread and releases the lock. The waiting command returns the title it saved. A longer write still has a limit, and the caller can report that the notebook is busy.
