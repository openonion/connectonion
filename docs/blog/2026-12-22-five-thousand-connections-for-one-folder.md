# Five thousand connections for one folder

`co syno upload` could send a 41 GB file to a NAS at 80 MB/s. It could not send a folder of 2,805 small ones. It could not even say what it would do: the dry run failed too.

Before sending anything, it asked the NAS about every file by name. Is this one there? And this one? Each question opened a new encrypted connection, asked, and hung up. Thousands of questions, and one slow answer among them ended the whole plan with "The connection failed".

A folder that isn't on the NAS cannot have anything in it. That is one question. A folder that is there can be listed, and that is one question too. We built a small stand-in for the NAS and sent it 2,805 files. The old code opened 5,858 connections. The new code opens one. The dry run went from 13.5 seconds to 0.3.

Then came the second wall. Every NAS command had 60 seconds, all in. Those 8.9 GB need nearly two minutes at full speed, so a perfect upload would have been stopped halfway. Now an upload or a download runs as long as something is moving, and stops after a minute of nothing. If you type `--timeout`, that is still a limit for everything.

A slow answer to a question is asked again. A file is never sent again on our own guess, because the NAS may already have it.

"The connection failed" is gone as well. It used to mean a wrong name, a closed port, a sleeping NAS, or a Mac that keeps co off the home network without telling anyone. Now the message says which one, and which address it tried. For the Mac it names the setting to open.

The certificate you pass with `--ca-cert` also stopped depending on your Python. The NAS's own certificate worked on 3.13 and failed on 3.12. A plain private CA could do the opposite. Now the file you name is the one we trust, and a certificate for some other host is still turned away.

We have not run this against a real NAS or a real Mac with the permission off. The stand-in speaks real HTTPS, but it is ours.
