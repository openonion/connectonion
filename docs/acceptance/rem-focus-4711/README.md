### Display menu and nightly activity

Refs #4711 and #4709. A keyboard user opening Display on a phone had to find the selected privacy level again. Move focus to the active radio item and support the arrow keys, Home, End and Escape. Return focus to Display after selection or cancellation.

The 22-run activity fixture also exposed overlapping marks. Give the change indicator room around a run count on the full chart. Two short failures split the curve into distinct groups but do not produce the warning reserved for a long stuck run.

Synthetic Chrome captures. Both charts use the same 22 runs and two brief failures. The phone screenshots show keyboard focus.

| State | Before | After |
|---|---|---|
| Display at 375 | ![Before](before-privacy.png) | ![After](after-privacy.png) |
| Display at 568 × 320 | ![Before](before-landscape.png) | ![After](after-landscape.png) |
| Activity at 390 | ![Before](before-night390.png) | ![After](after-night390.png) |
| Activity at 1400 | ![Before](before-night1400.png) | ![After](after-night1400.png) |

The tests now check the visible header search, settings under Advanced and the sources after the note. Replace the saved night summary when replacing the detailed runs. Check failed groups, dot collisions and the successful trace separately.

Run with CO_REM_BROWSER_TEST=1 and pytest on tests/e2e/cli/test_rem_reader_design_browser.py and tests/e2e/cli/test_rem_source_cards_browser.py with -k 'passages_removes or org_display_name_keeps or mobile_record_keeps or mobile_browse_privacy or hypnogram_clusters'. Ten passed. Browser coverage only.

Independent review reproduced an offscreen selection on a short phone. At 568 × 320 the Public only row started at y=413. The menu now scrolls internally with the selected item at y=206–295. End reaches the last action, and Escape returns focus. The activity timestamp uses the same secondary color as the text below the graph.
