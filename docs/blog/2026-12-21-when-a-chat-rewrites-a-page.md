# A small chat update had to rewrite a whole page

In an overnight run, the WeChat count grew by forty. Neither of the two candidate pages gained a citation from the batch.

Both pages already had a history. The model received a working copy and a request to edit it in place. It reworded old lines and tried to replace some of them. The retention check could no longer account for the original claims, so it kept the previous pages intact. Asking the model to repair the draft still left missing lines.

We had tested short conversations on stubs. A stub has almost nothing to lose. We needed a case with a cited opening, an existing source number and a privacy mark. Even a single new message is a different writing task on a page like that.

REM already knows how to merge a few new bullets into a section. On a person page with cited history, it now asks for that smaller edit when a new WeChat conversation arrives. The writer can still correct a fact with explicit evidence. It can leave the update empty when the chat only mentions the person. A stub still needs a whole page.

The first replay caught a conflict in our own instructions. We asked for a hidden headline under each open thread. The patch reader accepts only cited bullets. It rejected the headline twice. The writer now leaves those headlines to the later pass. An empty supplement also needs an explicit `NO CHANGE` in the report, so a missing answer can be retried.

The report also names a draft that would remove an earlier claim. This check runs before a new citation audit. Showing a previous audit result here could suggest the new draft was ready when it had never reached that step.

With a two-call limit the next replay saved the page and its citations on the second night. Then catchup exited with a budget error. The resumed review had consumed the last call, and rollover tried to open another source batch. A spent budget now leaves that read for the next night while the translation queue can still run.
