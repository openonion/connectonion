# The second slash that was no segment

A NAS path is only accepted if every segment is real: a `.`, a `..`, or an empty
slot between two slashes is refused before any request reaches DSM. `/home//a`
was refused. `//` was not.

The check looked at `value.rstrip('/').split('/')[1:]`. For `//`, `rstrip`
removed *both* slashes, leaving an empty string whose split has no segments at
all, so the "no empty segments" loop had nothing to reject. The path was then
normalised with that same `rstrip`, turning `//` into `/` — the share root.

That matters for a tool whose whole contract is an explicit complete path. A
caller that meant a folder and mistyped two slashes could be pointed at the
root of the NAS, where a later listing or transfer would operate on a much
wider scope than the one they named.

The fix keeps one trailing slash cosmetic and checks the rest. `/` is still the
root; `/home/` is still `/home`; `//`, `///` and `/a//` are now rejected with the
same `invalid_path` error as `/home//a`.

Verified with the new path tests and the existing `test_synology_files.py`:
25 passed. Against the old check, three of the new cases failed with "DID NOT
RAISE SynologyError".
