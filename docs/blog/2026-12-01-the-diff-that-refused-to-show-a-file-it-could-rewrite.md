# The diff that refused to show a file it could rewrite

Every write this tool performs is approved from a diff. The diff is the only thing the person sees before saying yes, so it has to be produced before anything else can happen — which put it in the worst possible place for the one line that read the old file with a strict `encoding="utf-8"`.

A `café` written by some older editor, one saved as latin-1 or GBK, was enough. `read_text` raised `UnicodeDecodeError` on the byte `0xe9`, and the exception came out of the tool: out of `diff()`, and out of `write()` before the approval prompt existed. The interesting part is that the write itself was never in doubt. Those same bytes would have been replaced with UTF-8 the moment someone approved. Only the preview could not be built, and without a preview there is no approval, so a file the tool could perfectly well write became a file it could not touch at all.

The tempting fix is to swallow the exception and show an empty diff. That would be worse than the crash: an empty diff against an existing file reads as "no changes", which is a lie about a write that is about to replace every byte.

So the old file is now decoded leniently, and the diff carries a first line saying it is not valid UTF-8, which byte and at what offset, and that the `-` lines below are shown with replacements. The write is not blocked and the person approving it is told, in the same screen, that what they are looking at is an approximation of the old content rather than the old content.

The rest is unchanged on purpose. A UTF-8 file gets exactly the diff it got before, with no note, because the common case should not pay for the rare one.

What is unproven: whether anyone reads that first line. The note is the only signal that the left-hand side of the diff is approximate, and there is no test that can say whether a person approving a write mid-session stops to read a comment line above a diff. The tests pin that the note is there and that the diff is still produced; the reading is the person's job.
