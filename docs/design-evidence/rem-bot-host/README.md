# REM Bot device selection

An independent AI review of the live REM reader used synthetic devices and a disposable notebook in Chrome. Coverage was limited to Bots → Executive Assistant → Settings. The reviewer found two problems.

* **P1** Ambiguous device labels could send a prompt to the wrong computer. The selector distinguishes this computer from paired devices and shows an address suffix. Check that the same choice survives a reload.
* **P2** The unavailable label clipped on a phone. The shorter label now fits at 390 pixels. After revocation, Save stays disabled until the owner selects an available device. The runtime also refuses a new turn on the revoked Host.

The browser regression test checks the saved choice and revoked state. These images show the recheck. They do not demonstrate execution on a second physical computer.

[Desktop, local](bot-host-1440-1.png) · [Phone, paired](bot-host-390-1.png) · [Phone, revoked](bot-host-390-0.png)

```sh
CO_REM_BROWSER_TEST=1 python -m pytest -q tests/e2e/cli/test_rem_hand_any_row_browser.py -k paired_host_selector
```
