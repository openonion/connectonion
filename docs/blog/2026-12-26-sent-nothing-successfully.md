# Sent nothing, successfully

*2026-12-26*

`co send <address> ./footage/` sends the files inside a folder. Point it at a folder whose files are not there yet, say an export that has not finished or a path one level off, and it printed nothing at all and reported success. The person waiting on the other machine gets nothing, and the person who sent it has no reason to look again. An agent has even less, because it goes by the exit code.

The command was doing what it was told. It made a list of files, went through the list, and every file on it had arrived. The list was empty. A missing folder was already refused by name, so the check looked complete. A folder that exists and holds nothing fell between "no such file" and "sent".

Now it says that nothing was sent, names the folder, and exits with an error. If you send several things and only one of them is empty, the rest still go.

This was found by reading the code and tried on an empty folder made for the test. Nobody has reported losing a delivery this way.
