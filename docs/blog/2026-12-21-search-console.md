# How many of those pages did Google index?

A sitemap report showed hundreds of documentation URLs. We wanted to know how many a reader could find on Google. The tempting answer was the number already on screen.

That number measured what we had submitted. We picked one guide and changed the question. What does Google know about this exact URL? The answer lives in URL Inspection. Which words bring readers to that guide? That takes a separate Search Analytics report.

Moving those questions into the terminal uncovered another ambiguity. The browser had more than one Google account, and the mailbox that received alerts could belong to a different person from the owner of the site. Our first live CLI request reached Google and came back with a 403. Being signed into the browser had told us nothing about the terminal's permissions.

So the first step in the [Search Console workflow](../cli/gsc.md) is now `co gsc sites`. You can check the properties and access levels before you run a report. Reading an alert in Gmail leaves that choice alone. Submitting a sitemap takes an explicit confirmation. And the next time someone asks about a guide, we can keep the evidence for that URL separate from the count on the sitemap.
