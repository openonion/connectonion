# The link that was not a web link

Reading an HTML mail used to lose every URL in it. The fix, some months ago, was to keep the address: when an anchor is turned into text, its words stay where they are and the address follows in angle brackets, the convention plain mail has used for decades. It was written for a specific failure — two reference-check questionnaires whose links carried a per-recipient token, mail that read as complete while the one thing it existed to deliver was gone.

The step that turns anchors into that text was careful. The step that deletes the remaining tags was not, and it ran afterwards, over the same string. `<[^>]+>` cannot tell a tag from the address that had just been written in angle brackets, so it ate the addresses back out. The fix for that was a lookahead: spare anything that looks like `scheme://`.

That lookahead is a guess about which addresses matter, and it guesses wrong for every address that is not a web link. `mailto:ana@example.com` has no double slash. `tel:+15550100` has none. A relative `/unsubscribe?token=abc` has none either, and it is the one link in a marketing mail that a reader actually needs. All three were written into the body and then deleted, and the sentence around them survived intact — "unsubscribe here ." — which is precisely the shape of the original bug, arriving through a different door.

The repair is to stop writing the address as something the next step can mistake for markup. It is written as `&lt;url&gt;`, and the final unescape turns it back into `<url>` after the tags are gone. The lookahead stays, because a plain `<https://…>` written by the sender is still an autolink worth keeping, but nothing this code produces depends on it any more.

The lesson is narrow and worth keeping: a comment that says "this cannot tell those apart, so we taught it a pattern" is an admission that the pattern has an edge. The edge here was every address without `//`, which is most of them. Encoding the thing so the ambiguity cannot arise is a smaller idea than teaching the matcher more patterns, and it survives the next scheme someone invents.

What is still unproven: this was checked against hand-written HTML in the shape Outlook sends, not against a real message. Outlook wraps its links in anchors, so an autolink in the wild may never take the path the lookahead still guards — the test for that case is there to keep the behaviour from drifting, not because I have seen it.
