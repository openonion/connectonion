# The mail inside the mail

*2026-12-26*

Someone forwards you a contract as an attachment and writes one line above it: "Please check clause 4 in the mail below." `co gmail read` showed you the contract. The line telling you what to do with it was gone, and nothing said so. A bounce had the same shape. Instead of the notice saying the address does not exist, you got your own email back.

An email is a tree of parts. The part with the words can sit a level down, because many mails carry a plain and an HTML version side by side in a box of their own. So the reader opens every box it meets and takes the first text it finds. An attached email is also a box with text in it. It opened that one too, and the words inside won over the ones above it.

For an agent this is worse than an error. It gets a clean piece of text from the wrong person, and answers that.

The reader now keeps the text of an attached email aside. It is shown only when the sender wrote nothing at all, since an empty page would help nobody.

We built these mails by hand and read them through a fake Gmail. Real bounces come in more shapes than the one we wrote.
