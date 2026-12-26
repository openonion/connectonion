# A delete that is a move

An agent wanted to know how fast it could send files to a NAS. It uploaded 200 MB of random bytes, read the clock, and was done. The 200 MB stayed. `co syno` could make folders, copy, move and upload, and had no way to take anything back.

That was on purpose. A delete command in the hands of an agent is one mistyped path away from a very bad day. But having none means every test file, every half-finished upload and every wrong folder waits for a person to find it.

A Synology shared folder can have a Recycle Bin. DSM's own delete uses it when it is on. When it is off, the same delete erases the file, and the answer looks the same. So `co syno trash` does not use DSM's delete at all. It moves the item into the bin, the way you would move a file into any folder. If there is no bin, there is nowhere to move to, and the command stops and tells you which setting to turn on. The worst mistake it can make is putting something in the wrong place.

It keeps the path. `/home/docs/old.pdf` becomes `/home/#recycle/docs/old.pdf`. If that name is taken, the new one gets the time added and the old one stays.

A folder needs `--recursive`. A folder with more than 100 files also needs `--expect-files` with the exact number. You get the number from `--dry-run`. If you thought it was twelve and it says four thousand, you have learned something in time.

There is no option to delete for good. Emptying the bin is a job for you, in DSM.

We tested this against a stand-in, not a real NAS.
