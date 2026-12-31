# A link to one paragraph

`co notion` could create a page and not remove it. An agent that made a page in the wrong place had to ask a person to clean up. Now there is `co notion trash`, and `co notion restore` to undo it.

Writing it turned up a link that means two things. Notion lets you copy a link to a single paragraph. It is the page's link with the paragraph's id after a `#`. Everywhere in `co notion` such a link means its page, which is right for reading and for `append`.

For `trash` it is wrong. Somebody who pastes a link to one paragraph and asks to remove it would lose the page around it. So `trash` refuses that link and says why.

The preview says what you need before you agree: the title, whether it is a page or a database row, how many pages are directly inside, and how to undo it. Usually that is `co notion restore`. Notion's API cannot restore a page at the top of a workspace, so there the preview says that only the Notion app can.

Single paragraphs are not included. Notion's documentation says a deleted block can be restored with an update, and also that updating a block in the trash returns "not found". Until we have tried it on a real page, `co` will not remove something it may be unable to bring back.
