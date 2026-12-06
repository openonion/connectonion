# The reserved name with a space

Attachment filenames arrive from a provider. Before saving one, the tool
strips path separators, replaces illegal characters, removes trailing dots and
spaces, and prefixes Windows device names such as `CON` or `LPT2` with an
underscore.

The prefix check looked at `filename.split(".")[0]`. For `CON .txt` that piece
is `CON ` — with a space — so it did not match the reserved set. Windows strips
trailing spaces and dots from the stem when resolving device names, so
`CON .txt` is still the `CON` device. The tool would have tried to write an
attachment into a device instead of a file, with the usual surprising result.

The safe name builder now strips trailing dots and spaces from the stem before
the reserved check. It is a small function of its own so the filename contract
can be tested without a mailbox, a network call, or Windows.

Verified with 12 new cases and the existing `test_mail_attachments.py`: the
new cases all pass; running the old formula against them leaves `CON .txt`,
`CON  .txt`, `nul .txt`, `com1 .pdf` and `LPT2 .log` unprefixed. One existing
symlink test fails on this Windows box because creating symlinks needs a
privilege the sandbox does not have; it fails identically on `main` and is
unrelated to this change.
