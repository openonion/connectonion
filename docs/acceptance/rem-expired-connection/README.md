# Inspect an expired connection in a saved reader

Use the synthetic Chinese Gmail fixture in test_rem_quiet_source_phone_browser.py. The browser blocks HTTP and HTTPS traffic. No real login is attempted.

| Screen | Previous To Do | Current To Do | Selected service |
| --- | --- | --- | --- |
| 390 px | ![Before](quiet-before-390.png) | ![Status](quiet-link-390.png) | ![Gmail](details-390.png) |
| 1440 px | ![Before](quiet-before-1440.png) | ![Status](quiet-link-1440.png) | ![Gmail](details-1440.png) |

Open the expired Gmail task, inspect the service and return using To Do. The snapshot provides information only. It does not run a command or start an authentication flow. The separate night layout test exercises the component in isolation.
