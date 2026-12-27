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

A Google credentials file has the same problem in reverse. Copy the value
of `GOOGLE_APPLICATION_CREDENTIALS` and the remote program gets a path on
your laptop. It needs the file at the other end of that path. With
`--secret-file GOOGLE_APPLICATION_CREDENTIALS=./job-credentials.json`, the
CLI sends the contents and the backend sets the variable to the new path.

We tried that path with a throwaway value, a local HTTPS server and the
real CLI. A setup script checked that the uploaded file matched a separately
injected value. We ran FFmpeg in a local stand-in for the sandbox and got
an empty output string. That was intentional. A shell with access to
credentials could print them. We checked the exit code, downloaded the
clip and asked ffprobe what was inside. Twelve H.264 frames, one second of blue.
