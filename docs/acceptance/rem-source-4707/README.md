### Source privacy in the Host reader

Refs #4707 and #4187. A person sharing a project page switches to Hide labelled passages. Chrome still exposed the WeChat subject through the citation tooltip and accessible name. The row appeared safe even though the tooltip disclosed the name.

Reuse the anonymous source summary and exclude the sender, conversation, original ID and excerpt from the restricted WeChat row, search index and label. Keep the channel and date. The default view and Show all still recover the original. The list no longer needs a second WeChat-only redaction branch. Keep the 2200-line check in place.

Synthetic project in Chrome, private subject SecretStudio. The browser title and aria-label changed from “Source: WeChat, subject ‘SecretStudio’” to “Source: WeChat, 7 days ago” at both widths. Screenshots capture the visible row. The regression test inspects the DOM and search index, including the tooltip.

| Width | Before | After |
|---|---|---|
| 390 | ![Before](before-390.png) | ![After](after-390.png) |
| 1280 | ![Before](before-1280.png) | ![After](after-1280.png) |

Independent AI review found a mislabeled capture in the privacy test. Rechecked both states after splitting the capture. [Public only closes the person page](privacy-public-1440.png). [Hide labelled passages still shows unlabelled information](privacy-passages-1440.png).

| Local command | Result |
|---|---|
| python -m pytest tests/unit/test_rem_reader.py tests/unit/test_rem_reader_threads.py tests/unit/test_rem_public_only_names.py tests/unit/test_rem_reader_ui_architecture.py | 521 passed |
| CO_REM_BROWSER_TEST=1 python -m pytest tests/e2e/cli/test_rem_privacy_levels_browser.py tests/e2e/cli/test_rem_source_cards_browser.py | 43 passed, then reran the split capture successfully |

The synthetic DOM now reflects class and attribute removal. The open card closes on entering either restrictive mode and stays closed on repeated selection. The new browser test failed at both widths before the fix. No live account, native device or full CI matrix tested here.
