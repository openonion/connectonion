# Saving a note on Windows

`co obsidian` could read a vault on Windows but refused to save to one. The refusal was deliberate. On macOS and Linux the save holds the folder open and does every step relative to that handle, so nobody can swap the folder for a link halfway through. Python offers no such handle on Windows.

Windows has rules of its own that help. A file that is open keeps its folder from being renamed. A rename fails if the new name is taken, instead of overwriting it. So the Windows save puts a small lock file in the folder first and keeps it open until the end. It is opened with "delete on close", so Windows removes it even if the command crashes. Then the new text goes into a temporary file, the note is checked again, and the temporary file takes its place.

Some things needed their own care:

- `A.md:x.md` looks like a note name, but on Windows it writes a hidden stream inside `A.md`. Names with `:` and the other characters Windows forbids are refused.
- Windows finds `A.md` when you type `a.md`. Without a check, a change would also have renamed the note.
- A note that another program holds open cannot be replaced. The command says so and the note stays as it was.

The preview and the printed confirmation are the same as before. Run that confirmation in PowerShell: `cmd.exe` does not understand the single quotes in it.
