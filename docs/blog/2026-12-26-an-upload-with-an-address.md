# An upload with an address

Every film our video machines finish has a place: a Drive folder for that film, with a subfolder for finished cuts. `co gdrive put` could not reach it. It knew one destination, the top of My Drive, where nobody wants a loose video.

So the finished films waited on the machine that made them.

Now you can say where:

    co gdrive put film.mp4 --in <folder-id>

`--in` is the word `co gdrive list` and `co gdrive verify` already used for a folder. The request asked for `--folder`, so that works too.

Drive has a habit that makes this less simple than it sounds. It lets a folder hold two files with exactly the same name. Run the same upload twice and you get two copies, with nothing to say which one is right. So when you name a folder, `put` looks first. If the name is taken it stops, and tells you the id of the file that is there. `--keep-both` says you meant it.

Without a folder, `put` behaves as before and does not check. Scripts already depend on that.

The answer now includes the new file's id, its size and its md5, a short fingerprint of the contents that Drive works out for itself. If it matches the file on your disk, the upload is whole.

We tried it on a real Drive: one small file up, the second try refused, the fingerprint equal, the file in the trash. We have not tried it on a shared drive yet.

### A drop on the second chunk

We tested the two choices together. A caller gives the upload a new name
and picks a team folder. Our test server keeps half the second chunk and
drops the connection. The client asks how many bytes arrived and finishes
the upload. We check the bytes, the name and the parent folder. Checking
only the bytes would miss a complete file sitting in the wrong folder.
