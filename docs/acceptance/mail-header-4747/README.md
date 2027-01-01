# Identify the sender while reading a deep citation

Refs #4747. In the synthetic Chrome notebook, open Mara’s renewal citation about the export, then search the original for “Example footer”. At 390 px the result was visible but the sender was 1,688 px above the screen. After the change the sender and subject occupy y = 288–391, and the match is visible at y = 806–827.

| Width | Before search result | Open citation | Find in original |
| --- | --- | --- | --- |
| 390 | ![Before](before-390.png) | ![Open](open-390.png) | ![Find](search-390.png) |
| 320 | ![Before](before-320.png) | ![Open](open-320.png) | ![Find](search-320.png) |
| 1440 | ![Before](before-1440.png) | ![Open](open-1440.png) | ![Find](search-1440.png) |

## Release note

REM keeps the sender and subject in view while following a citation or finding text in long mail when the controls and header fit within the reader’s 36% height budget. A long subject or short viewport lets the header scroll with the message. Search accounts for the actual pinned area. The strip above Close now masks scrolling text.

## Verification

Exercise reduced motion, rotate to 844 × 390, find another phrase, return to portrait, wrap the subject and hit-test the highlight. Changing the privacy level closes the panel. Reopen an empty email and a long skill record to verify the original is still intact. No live inbox, physical phone or software keyboard was exercised.

## Open the title from Sources

The title opens a message directly, without a sentence to anchor it. Find previously tried to measure the missing sentence. In a two-message thread it also measured the first search bar, which could be inside a closed message. Each message now supplies its own measurements. With a 390 × 844 viewport, the match moved from y = 6222 to y = 806. The dated headers distinguish the two messages.

| Before | Selected message | Previous message |
| --- | --- | --- |
| ![Offscreen match](oldlist248-390-0.png) | ![Current](newlist248-390-0.png) | ![Earlier](newlist248-390-1.png) |
