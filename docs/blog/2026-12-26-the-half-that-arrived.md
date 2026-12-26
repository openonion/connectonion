# The half that arrived

*2026-12-26*

Many companies keep their files in Box, and Box has a good command line of its own. `co box` puts four things from it into the words that `co` already uses for Google Drive and OneDrive: find, list, get and put.

Downloading looked like the easy one. We ran Box's program, version 4.11.1, against a stand-in for its server on our own machine, and let that server break the connection in the middle of a 3,000 byte contract.

The program said nothing. After 40 seconds it was still waiting, and we stopped it. In the folder was a file called `supplier contract.docx` with 1,500 bytes. It had the right name and half of the content.

A second case was quieter. When a file of that name was already in the folder and we had told the program to leave it alone, it downloaded nothing and ended with success.

An agent reads the folder next. So `co box get` looks for the name before it starts and stops when it is taken. The download goes into a side folder, with a time limit. The file moves into place after its checksum matches the one Box keeps, and a broken download leaves nothing behind.

Uploading has a different risk: other people. Access in Box flows down from every folder above, so one look at the last folder is not enough. Before an upload, `co box put` reads each folder on the path and lists who can open the file, public links included.

`co box` is experimental. If a file does not arrive, write to aaron@openonion.ai with the command and what it printed.
