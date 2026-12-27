# Returning from a Memory search

Open the synthetic Mara record, search for Mara, submit and press browser Back once. Chrome opens To Do on f2c51b374. With the change it restores the original record.

| Width | Before | After |
| --- | --- | --- |
| 375 | ![To Do](before-375.png) | ![Person](after-375.png) |
| 960 | ![To Do](before-960.png) | ![Person](after-960.png) |

Run `CO_REM_BROWSER_TEST=1 python -m pytest tests/e2e/cli/test_rem_search_return_browser.py` with Chrome installed. The directory cases also refine a query and return to People in a second Back action.
