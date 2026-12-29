# The folder you had to open a browser for

While checking every `co gdrive` command before a release, we asked a plain question: what would an agent need to hand six films to a client? It could upload them with `co gdrive put`. They would land at the top of the Drive, next to everything else. There was no command for making a folder, and none for moving a file into one. The next step was a browser.

Sharing had the same shape. `co gdrive share` could let a person in. Nothing could let them out again.

Three commands fill that gap: `mkdir`, `mv` and `unshare`.

Each one hides a small trap. Drive is happy to hold two folders with the same name, so a script that runs twice leaves two, with half the films in each. `mkdir` looks first, and gives the id of the folder that is already there. `unshare` reads the access list before it touches anything: it refuses the owner, and says so when the address was never on the list.

The quiet one is `mv`. A file takes on the sharing of the folder it lands in. Moving a draft into a folder the client can open shows the client the draft, and no line of output looks like sharing. So an unattended agent now has to ask before `co gdrive mv`, just as it does before `co gdrive share`, and the command ends by pointing at `co gdrive access`.
