# An upload that asks what arrived

`co gdrive get` has survived bad Wi-Fi since we taught it to resume. `co gdrive put` had not. If the connection dropped near the end of a two-hour recording, the command printed an error and you started again.

Drive has resumable upload sessions, and we were already opening one. Then we let any failure end the command. The session was still there on Drive's side, holding most of the file, and nobody asked it.

Now `put` sends 8 MB at a time. When a request fails, it asks Drive how many bytes it has, then sends the rest. You see it on stderr:

```text
the connection dropped at 512.0 KB of 1.8 MB; retrying from what Drive has (attempt 1 of 5)
```

My first version kept Google's client and called it again after a failure. The test for a dropped connection then hung for a full minute. Underneath, `httplib2` had reconnected by itself and sent the chunk again, but the chunk was a stream it had already read to the end. It promised 8 MB, sent nothing, and both sides waited for the timeout. Downloads already used a plain `requests` session that doesn't do this, so uploads now use it too.

The case I cared about most is the last chunk. Drive can receive all of it and lose the connection before it answers. A plain retry would leave two copies in your Drive. The test for this keeps the final chunk, closes the socket without a reply, and checks that nothing is sent twice.

Those tests upload over real sockets to a small local server that follows Drive's upload protocol. I have not yet pulled a cable during a real upload.

One limit remains. The session lives as long as the command, so stopping `put` and running it again starts from zero.
