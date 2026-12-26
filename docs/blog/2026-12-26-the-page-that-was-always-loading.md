# The page that was always loading

*2026-12-26*

Someone opened Lark's web messenger in WTF Browser and signed in. The chat list never appeared. They asked `co browser` for the page's text, then for a screenshot, to see what was wrong. Both gave up after 30 seconds. A small script of their own, run on the same tab, answered: the page was still marked as loading, and it had some text on it.

So the page could be read. We were asking in a way that waits. Our text command went through a helper with more steps than reading takes, and on that tab it got no answer. The screenshot command waits for every frame and font on the page before it takes the picture. On a page that is stuck loading, that moment may never come, and nothing in the error said so.

`get_text` now asks the page directly, as the script did. `take_screenshot` waits ten seconds for the page to settle, then captures what is there.

This does not make the chat list appear. That fault is in the browser itself, and the report stays open. We also had no browser on the machine where this was written, so it was tested with stand-in pages, not with Lark.

The tools you use to look at a broken page have to work while it is broken. Waiting for the page to be well first is waiting for the wrong thing.
