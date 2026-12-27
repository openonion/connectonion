# Which machine got the file?

*2026-12-27*

Run `co sandbox exec box-1 echo hello > result.txt` and look for the file with
`co sandbox entries box-1`. Where did it go?

Your shell opened a local file before the CLI even saw the command. And without
`--yes`, what went into that file was a preview. The remote machine never heard
from you.

This version gives the redirection to the remote shell.

```sh
co sandbox exec box-1 'echo hello > result.txt' --yes
co sandbox entries box-1
co sandbox download box-1 result.txt received.txt --yes
```

The last line also needs confirmation. From the server's point of view a
download is a read. On your laptop it creates a file. If you already have
`received.txt`, the CLI refuses before it asks the server for anything. It
also opens the destination exclusively in case another process created it
while the bytes were coming down.

We checked the trip through the actual oo-api routes with a stand-in for
Daytona. The file was called `报告 #1&+.bin`. An unescaped hash would cut the
path short, and a plus could come back as a space. The directory listing
returned the full name. The two bytes we got back were the ones we sent,
`00 ff`. That last byte catches a client that quietly treats a file as UTF-8.
