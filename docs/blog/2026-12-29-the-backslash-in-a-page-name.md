# The backslash in a page name

On Windows, `co rem open` could stop with one line: `Expected a relative notebook path`. The notebook was fine. Our own code had made the path.

A page in the notebook has a name like `people/ada.md`, with a forward slash on every system. When `co rem open` draws a page, it also looks for the page's last investigation and its earlier version. Both are files whose names come from the page's name. We built those names with Python's `Path`, and on Windows `Path` prints `people\ada.json`. The check that keeps a path inside the notebook refuses any backslash, so it refused ours.

A student who was trying co rem on Windows found the two lines and told us. The same mistake was in three more places: the working files behind `co rem investigate`, the older replies of a Bot, and the links that are rewritten when a page moves out of a nested folder. All five now write the forward slash.

We already opened the reader on a Windows machine before each release. That check opened an empty notebook, and an empty notebook has no page names. It now opens one with a page in it too.
