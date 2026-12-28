# Asking the router

A Mac could reach its NAS with every program except `co`. The cable was fine, the Wi-Fi was fine, and the NAS was fine. macOS keeps a list of programs that may talk to the local network, and `co` was not on it.

The list says nothing when it blocks someone. The blocked program just hears "no route to host", the same words it would hear if the NAS were switched off. A few days ago we taught `co syno` to mention the permission when that happens. But you only saw it after a command had already failed.

`co doctor` now checks beforehand. The hard part was what to check. Asking the NAS is no good: if it doesn't answer, it may simply be off, and we would be blaming macOS for a power button.

So we ask the router. The Mac is using it at that moment, so it has to be there. It doesn't matter what it says. It can refuse, or not answer at all. Only "no route to host" means that something is standing in between, and then `co doctor` names the setting to open and the program to allow.

It is a warning, not an error, because plenty of people never need the local network. If there is no ordinary router to ask, for example behind some VPNs, the line is left out.

On our Mac, where access is allowed, the check says so. We have not yet watched it on a Mac where access is blocked. That case is only covered by a test that returns the error from the original report.
