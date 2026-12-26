# The flag that did nothing

`co syno storage disks --refresh` looks like a promise: skip the saved answer, go and ask the NAS. There was no saved answer. All five status commands read the NAS live every time, and `--refresh` was accepted and dropped.

In September we made the help honest. It said the flag was "accepted for compatibility". That was true, and it still left five commands with an option whose only documented effect was to have none. Two of the examples in the help even used it, so an agent reading them would learn to type it.

So it is gone from `co syno status`, `network status`, `storage status`, `storage disks` and `service list`. A script that still passes it now gets a usage error. Delete the flag and the command does exactly what it did before.

The results carry `checked_at`, the time the NAS was read. That answers the question people had when they reached for `--refresh`.
