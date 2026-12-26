# The file nobody owned

*2026-12-26*

`co gdrive verify` answers one question before you delete a file from your computer: is there a real copy on Drive? It compares the bytes, then it looks at who owns the copy. If somebody else owns it, they can delete it any day, so `verify` calls it a `shared_copy` and exits 1. That rule has kept people from trusting a backup that was not theirs.

While trying uploads into a shared drive, I ran `verify` on a file that had just gone there. Same name, same size, same bytes. The answer was `shared_copy`, as if a stranger owned it.

Nobody did. A shared drive belongs to a team, and a file in it has no owner at all. Drive tells us this by leaving the owner out of its answer. We had read a missing answer as "not yours".

Now `verify` also asks whether the file is in a shared drive. If you name the folder with `--in`, a matching file there counts as `on_drive`, because you said where the copy should be. Without `--in` the careful answer stays, since a match somewhere in a drive you can merely open is not a place you chose.

This was tried against a stand-in for Drive, not a real shared drive.

A field that is not there can mean no, or it can mean the question does not apply. It is worth checking which before you act on it.
