# The worker exited cleanly. Where did the task go?

A morning status can look reassuring when the worker finished with exit code zero. Try opening the task it picked up. If the worker only prepared the workspace and left before submitting a result, the task is still waiting.

We replayed that sequence with a pending task and no submission. REM reported partial progress and zero accepted results. That gives the next run a reason to pick the work back up.

Another run can fail before it even opens the workspace. For that case the receipt keeps a short diagnostic when the final event identifies a routing failure. A test removes the worker log before reading the status again. The explanation survives without copying private log text into the report.

Both checks belong in an upgrade test. Otherwise installing a new reader can quietly change what a completed night means.
