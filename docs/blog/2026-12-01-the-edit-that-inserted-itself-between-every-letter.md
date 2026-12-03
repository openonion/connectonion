# The edit that inserted itself between every letter

`edit()` exists so a change can be small: name the old text, name the new text, and nothing else in the file moves. It also counts. `content.count(old_string)` decides whether the search is unique, and two occurrences with `replace_all=False` is an error that shows you both lines and asks for more context. That count is the whole safety story, and it has one blind spot.

An empty search string occurs at every position in the file, including before the first character and after the last. So `edit(path, "", "X", replace_all=True)` on `hello world` does not replace one occurrence or thirteen — it interleaves, and the file becomes `XhXeXlXlXoX XwXoXrXlXdX\nX`. The tool then reported `Replaced 13 occurrences` and returned a success message.

The sibling tool already knew. `multi_edit()` validates each operation and answers an empty `old_string` with `Edit 1 missing 'old_string'`. Two functions in the same directory, doing the same kind of work on the same files, disagreed about whether an empty search string is a mistake.

The fix is the same question `multi_edit` already asks, in the same place it asks it: before the count. Not because the count is wrong — it is exactly right, thirteen is the correct number of empty positions in that string — but because the number is answering a question nobody should have asked. The message now says the search is empty and points at `write()` for replacing a whole file, which is what someone reaching for an empty search is usually trying to do.

There is a second, quieter case. Without `replace_all`, the same input produced `String appears 13 times in ... Use replace_all=True to replace all, or provide more context to make it unique.` That advice is worse than useless: the fix it suggests turns a harmless error into a corrupted file. Both entry points now name the empty search.

What is unproven: whether a model actually passes an empty `old_string` often enough for this to have mattered. I found it by asking the function a question no careful caller would ask. The tests pin that the answer is a refusal and that the bytes on disk are untouched; how often the situation arises is a guess, and the cost of being wrong is a silently rewritten file, which is why it seemed worth a guard either way.
