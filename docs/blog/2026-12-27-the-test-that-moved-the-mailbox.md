# The test that moved the mailbox

*2026-12-27*

Three handoff tests failed in a long run and passed alone. Each one said that the sender never noticed a reply. A handoff that loses replies is a serious bug, so "it passed the second time" was not a good enough answer.

The handoff code was fine. An earlier test, about setting up a Mac, had swapped out the function that says where `~/.co` is:

```python
monkeypatch.setattr(environment, 'global_config_dir', lambda: root)
```

While that swap was in place, the same test started a Host, and the Host imported the module that watches for handoff replies. The module keeps its own reference to the function, so it kept the swapped one. The test tidied up after itself, but only the original place. For the rest of that process the watcher read an old temporary folder, found no handoffs there, and reported no news.

It needed one order to happen: the Mac test first, and nobody importing the watcher before it. That is why it came and went.

The folder can already be chosen with an environment variable, `AGENT_CONFIG_PATH`, which is read on every call. The tests use that now, and nothing is left behind.
