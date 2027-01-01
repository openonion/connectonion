# Same size is not same file

`co syno upload` sent 93 GB of research data to a NAS. Then came the question that matters: can the original be deleted now?

`co syno` could not answer. It could show the size and the date of the copy. A copy can have the right size and the wrong bytes, and some uploads that day had been cut off halfway.

The NAS already knew how to check. It can read a file and give its MD5, a short fingerprint of the contents. There was just no command that asked.

Now there are three ways to ask. `co syno info PATH --md5` gives the fingerprint of one file. `co syno upload --verify` checks each file after sending it, and a bad copy counts as failed. `co syno verify ./data /home/archive/data --recursive` compares a whole folder and changes nothing.

`verify` looks at sizes first, because a different size already settles it. Only files of equal size are read, on both sides. Every file ends up as match, differs or missing. If even one is not a match, the command fails, so a script that deletes the original afterwards never gets that far.

Reading 40 GB takes minutes, so none of this happens unless you ask. If you stop the command, it tells the NAS to stop reading too.

The person who reported this had made the same request to a real NAS by hand, and the fingerprint matched. We have only run the new commands against a stand-in that speaks the NAS's language.
