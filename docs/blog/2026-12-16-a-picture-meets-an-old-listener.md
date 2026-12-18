# A picture meets an old listener

Someone tried to send a screenshot on WhatsApp. `co whatsapp send <chat> --image shot.png "caption"` printed `'text'. Next: co whatsapp log` and exited 1. Plain text to the same chat went out fine. Nothing arrived, and the log had no trace of the attempt (#3732).

We had seen that exact word before. In November (#3001) it came from a listener installed before pictures existed. Sending goes through the listener, because WhatsApp allows one connection per linked device. A listener that old reads every request as text, so it looks for a `text` key that a picture does not have, and the error it sends back is just the key's name. The fix then was a version check before queueing: if the running listener is too old, say so and suggest `co whatsapp listen --restart`.

That check only works when the listener says who it is. A listener from before `listen.pid` and `listener.json` holds the lock but records no pid, and the check treated that as "nothing to check" and let the picture through. A second, older listener still draining the same outbox would slip past it too.

So the check now waits a moment when the lock is held with no pid, since a current listener writes one immediately, and then names the listener as too old. And the sender reads the answer as well as asking first: a picture or file that comes back as only `'text'` was taken by a listener that does not know what a picture is. The message now says that, says nothing was sent, and gives the restart command.
