# Changing the memory behind a reminder

Suppose you save a reminder, link a person and then clear the link. If the reader rebuilds the task from its first event alone, the original person comes back. The history needs a way to record an empty list.

An owner edit now records which memory links should remain. An empty list clears them. Rebuilding a task keeps the original project, deadline and status. A Bot adding context cannot replace the owner's list.

The [reminder edit tests](https://github.com/openonion/connectonion/issues/4703) also retry the original creation request. The retry should return the edited reminder with its original ID.
