# Saved reader language · #4734

Configured Chinese first, configured English first with Chinese second, and a Chinese browser with no detected language. Each starts in Chinese. Read the original note, switch to English, reload, change back to Chinese, close Settings and enter People through Memory. The phone rail remains open after closing Settings.

| 390 | 1440 |
| --- | --- |
| ![Mobile Memory](language-390.png) | ![Desktop Memory](language-1440.png) |

Synthetic Chrome notebook. These checks cover interface language persistence and the original note. They do not verify native Apple layouts or live translation.

    CO_REM_BROWSER_TEST=1 python -m pytest tests/e2e/cli/test_rem_reader_design_browser.py -k chinese_interface_default
