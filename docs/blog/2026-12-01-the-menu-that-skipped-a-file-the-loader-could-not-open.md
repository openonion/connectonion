# The menu that skipped a file the loader could not open

The command menu learned to survive one broken file. It asks, before parsing, whether a file can be read at all — no frontmatter, unclosed frontmatter, invalid YAML, missing fields — and reports the reason instead of losing every other command to a traceback. That check has a line in it for a file whose frontmatter is not a mapping, because an empty `---\n---` block loads as `None`.

The loader never learned it. `load()` goes straight to `_parse_file`, and `_parse_file` took the `None` and asked whether `"name"` was in it. Python answers that question about a string by searching for a substring, and about `None` by raising `TypeError: argument of type 'NoneType' is not iterable`. So the same file got two different answers from two functions in the same module: the menu said "frontmatter is not a mapping" and moved on, and anything that called `load()` got an exception the method's own docstring does not list. It promises `ValueError` for a file it cannot use, and a caller that catches `ValueError` — which is the reasonable thing to do with that docstring — would have let the `TypeError` through.

A scalar frontmatter, `---\njust a string\n---`, was worse in a quieter way. `"name" not in "just a string"` is a valid substring test, so it raised the promised `ValueError`, but with the message "missing 'name' field" — describing a file that has no fields at all, which sends whoever reads it looking for a typo in a key that was never there.

Both now go through the same `isinstance(frontmatter, dict)` check the menu already used, and raise the same sentence. One file, one reason, whichever door you come in by.

The five failing tests in `test_slash_command.py` were failing before this change and still fail identically — they are not part of this.

What is unproven: whether anything actually catches `ValueError` around `load()`. I read the docstring and wrote the fix to match it; I did not find a caller in this repository, so the promise this restores is one made to whoever uses `SlashCommand` from outside.
