# Reading one project update

Search for Orchard in Memory, open it, read Notes, return and reopen. The synthetic notebook has one dated bullet and one note. WebKit used Apple reader scripts at 479c236 with the checked SDK and then the working SDK. These are browser screenshots, without live accounts, an iPhone or the native Mac shell.

| Width | Before | After |
| --- | --- | --- |
| 390 | ![Three updates](before-390.png) | ![One update](after-390.png) |
| 1280 | ![Desktop before](before-1280.png) | ![Desktop after](after-1280.png) |

[Chinese dark mode, 320](zh-320.png)

A single dated status stays in the project lead with its original link target and inline sources. Keep longer histories in Full memory. An absent file date stays absent. The mapped session date describes different activity. No change to the notebook, storage or copy action.

The first revision counted the sidebar as a second section. Count chapter headings inside the expanded project grid. Verify one section for Notes alone and two when Related pages also appears.

```sh
CO_REM_BROWSER_TEST=1 python -m pytest -q tests/e2e/cli/test_rem_reader_design_browser.py -k 'single_project_update or project_full_memory or project_focus_and_deep_note or project_without_current_insight or project_first_seen or project_has_one_boundary'
python -m pytest -q tests/unit/test_rem_project_data.py tests/unit/test_rem_project_pages.py
```

Seven selected Chrome tests and 156 unit tests passed. Browser coverage includes opening the cited source and retaining an older update. The existing project test also failed on the base because it expected five inline tasks. Check the five original lines and project-specific Today link per #3096.
