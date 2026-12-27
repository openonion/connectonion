# Back from a Memory search

I opened a person in Memory and searched for a project. Back skipped the person I had just been reading. Clearing the search worked, which made the two routes surprisingly different.

The first search had overwritten the person's entry in browser history. The reader now adds one entry when search starts and updates that entry as the query changes. Back returns to the person in one step. When a search link opens directly, clearing it stays inside Memory.

The [browser checks](https://github.com/openonion/connectonion/pull/4195) cover both a phone-sized window and a desktop window. They exercise Back, Escape and the clear control separately.
