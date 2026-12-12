# The pid that was already gone

`co whatsapp listen --restart` is offered in the same breath as the problem it
solves. When `check` sees a listener running older code, it says the listener
restarts itself within a minute, and that `co whatsapp listen --restart` does
it now. That sentence was a trap: for a listener started by an older release,
the command ended in a traceback and the listener it was meant to replace kept
running.

Two files describe a listener, and they are not the same file. The lock
decides whether one runs at all — the kernel holds it, and it is released when
the holder exits, whatever killed it. `listen.pid` only carries the pid for
people to read. A listener from 1.9.3rc7 held the lock without writing that
file, and the pid the file did name belonged to a listener from an earlier day.

`--restart` read the pid, sent it SIGTERM, and Python raised
`ProcessLookupError` on a process that no longer existed. Nothing caught it,
so the command died with a traceback before it could start a replacement, and
the one process that could be stopped was never asked to stop.

The repair keeps the distinction the two files already make. A pid that is
gone is nothing to stop, not a failure: those older releases wrote their pid
inside `listen.lock`, so the lock is read when the kill finds nobody there.
When the lock is readable and names a live process, that is the listener, and
it gets the SIGTERM. When the lock is unreadable — Windows keeps the locked
byte away from other processes — the command stops with one sentence saying
which pid is gone and that `lsof <lock>` names the holder, so the operator is
not sent back to the command that just failed.

Two regression checks pin this down. One leaves a stale pid in `listen.pid`
and a live one in the lock, and asks which pid was signalled: the answer is
the lock's. The other leaves neither, and asks what the operator is told: exit
code 1, no new listener, no traceback. Both fail on the old build, where the
first raises `ProcessLookupError` before either question can be asked.

A pid file is a note to a person, not a handle on a process. Reading it as
both is what made a restart do nothing while looking like it had tried.
