# The month a screenshot ended every run

Three long browser runs died on the same day, each with `429 Client Error` on the image upload. One had 70 steps behind it.

I took the 429 for a speed limit and wrote a message telling the agent to try again later. Then I read the server. The number behind it is a quota: 500 MB of new images per account over 30 days. Once it is used, the next screenshot is refused, and so is the one after that. Waiting a minute would have changed nothing.

A screenshot helps an agent, but the page's text is still there without it. When the quota is used, the plugin now keeps the words of the tool result, including the file's path, says that the image is not shown, and the run goes on. The image itself never falls back into the message as base64, and the same picture is not sent again on the next step.

Any other upload error still stops the run. A broken upload is something to fix, and hiding it would only make it harder to find.
