# The one OneDrive you could not open was your own

*2026-12-27*

`co onedrive` began with a stranger's folder. A partner had sent a link and wanted a PDF put in it, so the command learned to list, download and upload through links. If you wanted a file from your own OneDrive, you first had to make a share link to yourself.

Now it takes a path, the way you would say it: `co onedrive get "Documents/2026/report.pdf"`. It can search, make folders, move, rename, and put things in the recycle bin.

One surprise was how helpful an upload can be. As far as we know, if you send a file to `Documnets/report.pdf`, OneDrive makes the missing folder and reports success. The file is safe, in a folder with a typo for a name, where nobody looks. So `put` asks for the folder first and stops when it isn't there.

The other surprise was ours. The normal sign-in may read files but not change them, and the option that adds writing is called `--excel`, because Excel needed it first. A bare "permission denied" would have sent people to sign in again and get the same answer. The command now checks before it sends a change, and names the right option.

All of this was tried against made-up answers, not a real OneDrive. A tool built one request at a time can reach a stranger's files before your own. Walk through it as its owner now and then.
