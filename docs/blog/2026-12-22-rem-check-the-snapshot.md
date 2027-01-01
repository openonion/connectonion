# Which title would the backup restore?

We edited one task title directly in a disposable SQLite notebook and left its history alone. SQLite reported a healthy database. REM wrote the backup. Then we replayed the changes and got the old title.

The file had two answers to a simple question. Which title would someone see after recovery? Anyone who trusted the successful backup could discover the discrepancy only after putting the original away.

We could ask the owner to run a separate verification command. That adds a step at exactly the moment someone is trying to finish an upgrade. Checking the live notebook first also leaves time for another write to land before the copy finishes.

In the proposed backup path, REM closes the temporary snapshot, rebuilds the tasks from its journal in memory and compares the results with the saved rows. Only then does the file appear at the requested destination. Our edited title now stops publication and leaves the original available for inspection.

Replay costs memory and time as history grows. On one Mac, eleven local backups of 100 synthetic tasks with 200 changes took a median of 4.15 milliseconds each. That measures the backup call alone. A notebook with years of history still needs its own measurement.
