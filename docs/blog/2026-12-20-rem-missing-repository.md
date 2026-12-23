# When a disk error looked like a missing project

An overnight REM scan walks folders mentioned in past sessions. Some live behind a macOS permission prompt. Nobody is there to click Allow, so the scan needs to skip those folders and keep going.

That made a simple existence check appealing. Then we tried the case where the disk itself could no longer read the repository marker. On Python 3.14, the check returned false. A disk failure and an ordinary folder looked identical.

Reading the marker’s metadata directly lets us decide which failures are safe to skip. A missing marker, a path that stops being a directory, or a permission denial can all end this one probe. An input/output error needs to reach the caller while it still carries the cause.

Proving the distinction taught us the same lesson twice. Our first test made every metadata read fail. On Python 3.13 even pytest stumbled while checking its own directory. We narrowed the fault to the one marker and let every other call reach the real filesystem. All 35 scan checks passed on both versions. The useful question turned out to be how little of the world has to break to reproduce the problem.
