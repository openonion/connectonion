# The reply that lost its conversation

A mail program knows that a reply belongs to a conversation because the reply carries the ID of the mail it answers. The ID is a short line nobody sees, such as `<letter@example.edu>`.

Outlook writes long ones, often more than 78 characters. And 78 is where the Python library that builds our mail likes to break a line. An ID has no spaces, so there is nowhere to break it. The library then does what it does for a subject full of accents: it encodes the whole thing as text. What went out in that line was `=?utf-8?q?=3CPSAPR01...`, which is no longer the ID of anything.

This happened to replies saved with `co gmail reply --draft`. In your own Gmail nothing looked wrong, because Gmail is told separately which conversation the draft belongs to. The person who received it could see a new mail with no history.

A reply sent straight away was fine. It is built by an older part of the library that leaves long lines alone. That is also why nobody noticed: the common path worked.

The fix is to allow longer lines when a draft is encoded. Mail permits 998 characters, so the ID now goes out as it came, also when a file is added to the draft later.

We found it by building a forward command and reading the raw mail it produced. It was checked on made-up mail, with an ID as long as Outlook's.
