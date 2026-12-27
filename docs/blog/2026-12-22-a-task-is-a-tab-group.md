# A task is a tab group

Three agents share one browser, and the window shows eleven tabs. Which ones belong to the price comparison? `co browser tab ls` knows, because every agent says who it is and what the tab is for. The person looking at the window doesn't. They see eleven favicons and are afraid to close any of them.

Browsers solved this years ago with tab groups. So the words an agent already gives us now do a second job. `--for "compare prices"` names the group, and `--who alice` picks its colour. Two tabs for the same task sit together. A page the site opens by itself joins them. When the task ends, `co browser tab close --for "compare prices"` closes the lot.

The surprise was how you reach a tab group. The driver protocol has no call for it. Only an extension can do it, so co carries one: fourteen lines, no content script, no site access. Loading it was the other half of the work. Chromium takes a `--load-extension` flag. Google Chrome has ignored that flag since 137, but accepts the same folder from the driver that started it. We compared what a page can read about the browser with and without the extension, and found no difference.

The first version forgot the pages that sites open. A popup joined its group, then stayed behind when the tab that opened it closed, so the group stayed too. Now closing a tab closes what it opened, unless another agent has started driving it.
