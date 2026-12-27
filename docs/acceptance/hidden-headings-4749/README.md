# Navigate a record with private passages hidden

Refs #4749. Synthetic Chrome notebook. Choose Hide labelled passages with a private next step or a project whose only decision is private. The old page kept the labels and the project links. Both pages hid the original text in these checks.

| Record | Before | After |
| --- | --- | --- |
| Owner 390 | ![Empty step](owner_next_step-390-before.png) | ![Step removed](owner_next_step-390-after.png) |
| Project 390 | ![Empty decision](private_project_summary-390-before.png) | ![Updated jump menu](private_project_summary-390-after.png) |
| Owner 1440 | ![Empty step](owner_next_step-1440-before.png) | ![Step removed](owner_next_step-1440-after.png) |
| Project 1440 | ![Empty decision](private_project_summary-1440-before.png) | ![Updated contents](private_project_summary-1440-after.png) |

## Release note

When the last readable step or decision disappears, REM removes the empty heading and updates page navigation. A mixed section keeps its public decision. Show all restores the private content and its links.

| Follow Full memory and sources on mobile | Desktop |
| --- | --- |
| ![Mobile](jump-390.png) | ![Desktop](jump-1440.png) |

The floating bar can cover part of the title during ordinary scrolling. After using the link the heading is visible and hit-testable in both layouts. No live data or physical devices were used.
