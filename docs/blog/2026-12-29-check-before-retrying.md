# Did Google change the text?

Suppose you replace “draft” with “first draft” across a slide deck. The request comes back with HTTP 200, but the reply has no result for the replacement. Run it again and you may end up with “first first draft”.

The command needs to distinguish two cases. An empty `replaceAllText` object means Google reported zero changes. A missing result leaves the outcome unknown. In that case the command gives you a read command so you can check the document before deciding whether to retry.

Eight offline cases cover missing and incomplete replies across Docs and Slides. Each checks that the command sends the write once and returns an error without printing a success result.
