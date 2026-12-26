# The import that stayed behind

After 1.9.9a10, two kinds of work landed on main side by side: fixes we wanted in 1.9.9, and connections to new services that are meant for 1.9.10. A preview cut from main would have carried both.

We could have hidden the new commands behind a list of names. That list is more code, and somebody has to remember to delete it. So 1.9.9a11 starts from the commit that 1.9.9a10 was built from, and takes 18 finished changes from main, one at a time. Main stays as it is.

A change that works on main can still depend on a neighbour. The fix for `co linkedin post` uses Python's `re` module. On main, the file already imports `re`, because an earlier change added that line. That earlier change was one of those we left out. The fix came over without any conflict, and the file then named a module it never imported.

Git had nothing to say about it, since no line was edited twice. The tests did. `co linkedin` could not load, so the check that reads every command's help page failed, and so did the Mac run that starts the command line for real. The import went in with the fix, and we looked through every changed file for other names that nothing defines. There were no more of this kind.

The new default browser asked for the same care. `co browser` now opens the paid WTF Browser, so before building the release we checked that the server charges what the message says: $0.005 for 15 minutes. We also installed the built package on a machine with no account. It turned to the free Chrome instead, and said why.

The habit we keep from this is small. When a change moves to another branch, read what it uses as well as what it edits.
