# Keep a request open · #4736

A later reply can make the request look handled while a signature is still missing. Enter the task, tap Not done yet once, reload, then follow the person link back to the same request. A later explicit completion removes the open-work link.

| Chrome | Before | Choice | After |
| --- | --- | --- | --- |
| 390 | ![Before](before-390.png) | ![Choice](detail-390.png) | ![Saved](kept-390.png) |
| 1440 | ![Before](before-1440.png) | ![Choice](detail-1440.png) | ![Saved](kept-1440.png) |

The synthetic notebook uses an intercepted Host. A second click 2 px above the lower edge must never complete the task. The correction is local. Storage denial shows session-only retention. Snapshot controls cannot claim to have changed the notebook.

    CO_REM_BROWSER_TEST=1 python -m pytest tests/e2e/cli/test_rem_reader_design_browser.py tests/e2e/cli/test_rem_project_today_panel_browser.py -k 'today_not_done_yet or snapshot_detail_prevents or reply_correction_storage or person_page_leads_with_the_record or project_today_panel_browser'
    python -m pytest tests/unit/test_rem_today.py tests/unit/test_rem_connections_browser.py tests/unit/test_rem_today_row_drawer.py tests/unit/test_rem_reader.py
