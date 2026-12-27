# Original messages in the REM reader

Open a numbered citation from a page's Sources list. A WeChat reference shows up to two earlier and two later cited messages from the same conversation on this page. The selected message is labelled. Mail uses the envelope view, with adjacent cited messages collapsed. All four images use fictional messages in Chrome. The widths describe browser viewports, and the captures show the evidence panel.

| Viewport | WeChat | Mail |
| --- | --- | --- |
| 390 × 844 | ![Phone chat](phone-chat.png) | ![Phone mail](phone-email.png) |
| 1280 × 850 | ![Desktop chat](desktop-chat.png) | ![Desktop mail](desktop-email.png) |

## Storage and access

The owner index at `.state/rem.db` now has a rebuildable `source_messages` table. The primary key includes the provider. A row carries the conversation key, direction, sender, timestamp, subject, To and Cc, body, retention metadata and archive fingerprint. The original archives still determine which bodies may be shown. Refresh deletes obsolete rows. No live provider request is made. The reader still applies its excerpt budget, label visibility and audience checks. WeChat stays local to the owner.

New WeChat citations persist a hash of the conversation identifier. Legacy citations lacking a verified conversation key remain single messages. The reader never groups messages by sender or subject. Mail that lacks a retained body keeps its existing header-only fallback.

## Verification

Run `python -m pytest -q tests/unit/test_rem_source_messages.py`. Check archive edits and deletion, an older index, overlapping provider IDs, room isolation and private visibility. For visual checks open the second of three cited chat messages with a fourth message from another room on the same page. Confirm three bubbles, the middle one on the right, and no fourth message. Open the email citation and check recipient, Cc, subject and text. Native applications are outside this browser check.
