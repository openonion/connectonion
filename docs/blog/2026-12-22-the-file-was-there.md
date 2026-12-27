# The file was there

A developer copied Codex sessions from Windows into WSL2. REM discovered the project, but its path stayed `D:\Projects\PROJECT_NAME` while the same directory was available to the Linux process at `/mnt/d/Projects/PROJECT_NAME`. A file citation had the correct SHA-256, yet the page was refused: "Cited file needs a hash or exact Git commit in a mapped repository."

The hash was right there in the citation. What was missing was the folder. REM reads a project's folders from the lines under Paths, and it only took a line as a folder when it began with `/`. `D:\Projects\PROJECT_NAME` doesn't, so the project had no folders, and no file can be inside no folder.

@mikemikimike wrote the first fix in #2598: in WSL, translate the drive path with `wslpath -u` before matching it. The command receives the path as a separate argument, not through a shell, and the file still has to resolve inside the project and match its hash.

Then we looked for the same assumption elsewhere and found it in about a dozen patterns. Claude Code sessions carried the Windows folder untranslated. A `file:` citation had to begin with `/`. Merging two pages kept only folders that began with `/`. So a notebook on Windows itself, where `D:\` is simply the folder's name, had the same trouble with no WSL involved. One pattern now says how an absolute path starts, and they all use it.

One of those patterns was a guard. An assistant's own transcript folder is not evidence, and the check that says so looked for `/.claude/projects/`. Teaching REM to accept `C:\` paths without also teaching the guard would have opened that folder on Windows. It now knows both spellings.

The message changed too. A file that exists, with a hash, in a folder the project doesn't list is now refused as "outside this project's folders", which is something a person can act on.

We don't have a Windows and WSL machine to run this on. The tests stand in for `wslpath` and check Windows spellings as text.
