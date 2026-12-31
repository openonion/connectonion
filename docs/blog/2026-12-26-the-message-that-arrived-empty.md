# The message that arrived empty

*2026-12-26*

Give an agent a photo and ask what is in it. With most models you get an answer. With an Anthropic model on your own key, neither the photo nor the question got there.

We were looking at something else, a chat that lost a message after a failure, and tried to send a picture along with some words. The words came out empty too. That was the surprise. A lost image is a common kind of bug, but a lost sentence next to it means the whole message went missing.

Every provider wants a message in its own shape, so there is a step that translates ours into Anthropic's. For a message made of parts, that step knew one kind of part: the result of a tool. Text and images were not on its list, and anything not on the list was skipped without a word. A screenshot from the browser travels the same way, so an agent on such a model had been working without seeing its own screenshots.

The step now carries text, images sent as data, and images sent as a link. The test sends one of each and compares the whole message, not only the image. It uses a stand-in for the API. We have not yet sent a real picture to a real model with this change.

A translator that meets a word it does not know should say so. This one left the word out and sent the rest, and nobody could tell from the reply that anything was missing.
