# Small desktop windows

Synthetic local reader in Chrome. No live account or mail transport. Resize to 960 × 320, then 960 × 200. Scroll the rail to Memory, open More, then Settings and Advanced. Escape should restore focus to Settings.

| View | Before | After |
|---|---|---|
| Primary destinations | ![Missing Memory](now226-960-320.png) | ![All three destinations](final226-960-320.png) |
| Settings | ![Clipped](vis226-960-200-settings.png) | ![Connections visible](final226-960-200-settings.png) |

[Short Memory](final226-960-200-memory.png) · [Phone control](final226-390-844-memory.png)

At 200 px height only one destination fits at once. Scrolling and Tab both reach all three. The automated checks cover geometry, labels, keyboard focus after closing Settings, the waiting count and the Advanced disclosure.

```sh
CO_REM_BROWSER_TEST=1 python -m pytest tests/e2e/cli/test_rem_reader_design_browser.py -k 'short_desktop_rail or the_rail_counts or the_settings_sheet or reader_settings_disclose or mobile_record_keeps or mobile_browse_privacy'
```

[At 180 pixels](pinned226-960-180-memory.png) the logo shrinks while Settings and the profile remain pinned. The static check for #3604 and both desktop routes cover this case.
