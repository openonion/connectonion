---
description: Opening co rem in O Chat from another device showed the page made for sharing, without the owner's Agenda, calendar or to-dos, and the first open after a while said "preparing". The Host now serves the owner his own page and builds it when it starts.
tags: [co rem, O Chat, Host]
---

# Your own notebook, from another device

Mira keeps her notebook on her Mac and opens it from her phone in O Chat. Two things went wrong.

First, the page that came back was the one made for sharing with other people. A shared page leaves out the owner's meetings, to-dos, weather and day plan, and it removes privacy-marked passages. But only the owner can open co rem over O Chat. The Host checks that the request comes from its admin. So Mira was getting the redacted page when she should have seen her own. Now the Host keeps a separate saved page for her. It has the same contents as the reader on her Mac, including Agenda, calendar and to-dos. It is compressed like the shared page, and it leaves out the link to the reader on 127.0.0.1, because that link carries a token and does not work on another device. The shared page has not changed, and it still removes everything marked private (#3435).

Second, the saved page lives in the system's temporary folder, and macOS empties that folder now and then. When the page was gone, the next open from her phone only started a new build, and she was told "REM is preparing your remote snapshot". Now the Host starts that build as soon as it starts. If the page is already up to date, nothing is rebuilt. A Host with no notebook folder does not try.

Issue: #3573.

The fix ships in the next preview after 1.9.8a7.
