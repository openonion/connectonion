# Memory search and return

Open Memory from To Do, enter Mara, wait without submitting, open the person, then return using the page link. The old phone view needed Enter to get past the first step. Screens use a synthetic Chrome fixture.

| Width and state | Before | After |
| --- | --- | --- |
| 390 typing | [Directory](before-390-query.png) | [Results](after-390-query.png) |
| 390 return | [Missing field](before-390-back.png) | [Editable query](after-390-back.png) |
| 1280 typing | [Results](before-1280-query.png) | [Results](after-1280-query.png) |
| 1280 return | [Results](before-1280-back.png) | [Body matches](after-1280-back.png) |

Run `CO_REM_BROWSER_TEST=1 python -m pytest tests/e2e/cli/test_rem_search_return_browser.py -q` with Chrome installed.

At 390 × 700, wheel to the end of the [full list](last.png). The last
result ends at y=604 above the bottom bar at y=626. Open it and use the
in-page link to return. The scroll offset stays at 216. With the
[project filter](filter.png), the filter stays selected on return and
the offset stays at 45. Desktop offsets for the same steps were 96 and 0.
