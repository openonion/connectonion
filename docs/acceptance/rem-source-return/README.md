# Returning from a saved message

The Chrome screenshots use a synthetic project and person. The interrupted read returns the original first and the rest of the conversation after a retry. Close once. Find the same button, inspect the number with a screen reader and open again. Switch to public before and after the reply.

| Width | Previous row | Returned row | Public |
| --- | --- | --- | --- |
| 390 | [Before](before-390-return.png) | [After](fixed-390-return.png) | [Channel](fixed-390-public.png) |
| 1280 | [Before](before-1280-return.png) | [After](fixed-1280-return.png) | [Channel](fixed-1280-public.png) |

Select Hide labelled passages on a person. The page stays open. Select Public only and the page closes. The default remains Cover sensitive as documented in docs/cli/rem.md.

| Width | Wrong scope | Active scope |
| --- | --- | --- |
| 390 | [Before](old-390-passages.png) | [After](fixed-390-passages.png) |
| 1280 | [Before](old-1280-passages.png) | [After](fixed-1280-passages.png) |

```sh
CO_REM_BROWSER_TEST=1 python -m pytest -q tests/e2e/cli/test_rem_{source_cards,privacy_levels}_browser.py
```

These checks inspect the accessible name in the browser. Verify actual VoiceOver speech separately.
