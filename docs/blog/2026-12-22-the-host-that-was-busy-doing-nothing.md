# The Host that was busy doing nothing

A Mac had been running `co ai` for about four hours. Pages had come and gone. The tasks were finished. The last line in the log said `ws- (0 active)`. The process still held 80 to 120 percent of a CPU, with 550 MB of memory and 25 threads.

We looked for a thread that had forgotten to stop, and there wasn't one. An earlier test drove 63 connections through a bare Host and saw 0.1 percent. The code had no loop spinning without a wait.

Two readings had sent us the wrong way. The sampling tool lists waiting threads beside working ones, so 25 threads did not mean 25 busy threads. And `0 active` counts only sockets opened straight to the Host. A page that comes in through the relay is never in that number.

So we started a real `co ai` with a 69 MB history and opened ten pages through a stand-in relay. Nobody typed. It sat at 101 percent and 550 MB, and stayed there. The profiler put four fifths of the time in one place: reading the history.

Each open page keeps a list of recent chats up to date. To do that, the Host asked "anything new?" once a second, and answered by reading and parsing every chat it had ever kept. Ten pages meant ten full readings a second. With a short history nobody would notice.

Now it looks at the file's size and time first. If they have not changed, and no chat is due to expire, there is nothing to read. The same ten pages cost about 1 percent and 253 MB.

The fix uncovered a second thing. The readers had been holding the file's lock so often that the once-a-minute cleanup rarely got a turn. With the lock free, cleanup ran on time, rewrote the same records, and told every open page that its place in the list had expired. Cleanup now leaves the file alone when there is nothing to remove.

We have not run this on that Mac, and we don't know how large its history was. Four pages on the same 69 MB cost about half a core.
