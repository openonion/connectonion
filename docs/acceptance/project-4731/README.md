# Memory → project → To Do · #4731

Chrome, synthetic notebook, offline. Open Harbour and follow the pending work link.
The old view promises two items, then shows unrelated global counts and an empty list.
Only one decision belongs in the actionable queue. The other line is background context.
Open the decision and go back. Switching directions keeps the project, clearing the filter keeps the direction.

| Width | Before | After |
| --- | --- | --- |
| 390 | ![Old mobile](before-390.png) | ![New mobile](after-390.png) |
| 1440 | ![Old desktop](before-1440.png) | ![New desktop](after-1440.png) |

The automated matrix includes 390, 820, 821 and 1440, both themes and English and Chinese.
The separate tab tests cover a deferred decision, both directions, only others visible, an inaccessible project and a previous title bookmark.
This tests the web reader. Native clients and live accounts require separate acceptance.

    CO_REM_BROWSER_TEST=1 python -m pytest tests/e2e/cli/test_rem_project_today_panel_browser.py
    CO_REM_BROWSER_TEST=1 python -m pytest tests/e2e/cli/test_rem_reader_design_browser.py tests/e2e/cli/test_rem_projects_activity_browser.py -k 'round_nine_ledger or project_focus_and_deep or project_record_is_knowledge or list_is_the_same_rows'
