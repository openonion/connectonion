# Files from a REM Bot

Each native Bot invocation receives a new, private output folder. Only final files placed directly in this folder by a successful run can become attachments. Never interpret a path, link or Markdown in a reply as permission to read a file. Preserve the text if staging fails and tell the owner to retry. Limit the set to five files and 3 MB combined. Reject links, nested folders, duplicates and incomplete sets.

A visible assistant message may include a files array with id, name, size and sha256. History, paging and cached overviews carry metadata only. To open a file, the authorized owner uses the existing OIP read with op bot_file, bot and id, or the authenticated local POST /rem/bots with action file, bot and id. Return the descriptor plus base64 data only when the same Bot still has the visible message and the stored content matches the descriptor. Never take a path from the caller. No automatic execution or outbound sharing.

Check the native turn, restart, old conversations, changed files, other Bots, visitor sessions and both reader transports. Verify the Apple preview separately.

A successful reply with only attachments lists the filenames as its caption. Temporary directory creation failure preserves text chat and disables delivery for that turn. An interrupted or failed run cannot publish files. Returned bytes live in the owner's private REM state. This change does not introduce expiry or automatic deletion. Treat retention and removal of unreferenced files as a separate release check.
