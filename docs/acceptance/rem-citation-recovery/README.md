# Checking a message while the Host recovers

US-12, issue #3987. These screenshots use synthetic data and controlled responses in Chrome. The source endpoint fails once with HTTP 503, then returns the saved message. The same gesture works at both widths.

| View | Before | During recovery | After recovery |
| --- | --- | --- | --- |
| 390 px | ![Incorrect missing message](before-390.png) | ![Reconnecting](interrupt-390.png) | ![Current message](restored-390.png) |
| 1280 px | ![Incorrect missing message](before-1280.png) | ![Reconnecting](interrupt-1280.png) | ![Current message](restored-1280.png) |

| Action | Observable result |
| --- | --- |
| Open once, wait for the Host | The selected original appears without typing, confirmation or a retry tap. |
| Close, then reopen a successful read | The original appears with no third request. |
| Close during backoff | No automatic retry or surprise reopening. Opening again reads the available original. |
| Return a denial | Restricted access is shown without an automatic retry. |
| Return a missing copy | The card stops requesting. A later opening can read a newly retained copy. |
| Press near the bottom of Close, then deliver the original before release | The same control stays within one CSS pixel and dismisses on release. |

Run with Chrome and Patchright installed.

```sh
CO_REM_BROWSER_TEST=1 python -m pytest -q tests/e2e/cli/test_rem_source_cards_browser.py
```

These browser tests exercise the reader. They do not establish that a paired phone has access to a private conversation.
