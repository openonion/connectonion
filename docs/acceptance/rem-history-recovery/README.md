# Check the conversation around a saved quote

US-12, #3999. The quote succeeds. The first request for the surrounding conversation fails with HTTP 503. These images use synthetic messages in Chrome.

| Width | Before | During interruption | Recovered without a second tap |
| --- | --- | --- | --- |
| 390 | ![One bubble](before-390-result.png) | ![Reconnecting](final-390-interrupt.png) | ![Conversation](final-390-result.png) |
| 1280 | ![One bubble](before-1280-result.png) | ![Reconnecting](final-1280-interrupt.png) | ![Conversation](final-1280-result.png) |

| Action | Acceptance check |
| --- | --- |
| Open a saved message | Keep its highlighted bubble visible while loading context. |
| Reach the bottom during an interruption | Resume with the same cursor when the service recovers. |
| Swipe back to the top during that retry | Fetch the earlier page without another gesture. Keep the first visible row in place. |
| Close before recovery or during a read | Do not reopen or update a dismissed card. |
| Access restricted | Explain that further messages are restricted. Keep the authorised quote. Stop retrying. |

Run `CO_REM_BROWSER_TEST=1 python -m pytest -q tests/e2e/cli/test_rem_source_cards_browser.py tests/unit/test_rem_source_messages.py` with Chrome. This covers the live HTTP reader. Offline files and native private schemes continue to use only their supplied data.
