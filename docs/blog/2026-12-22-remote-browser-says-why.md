# The browser that would not say why

Two people set up a Remote Browser on their own servers this autumn. Both lost an afternoon. One got `EGRESS_PREFLIGHT_FAILED: native browser egress boundary could not be proven` on the first page and nothing else, and behind that one line were four different causes: the engine was not installed, the daemon had no API key, an old engine could not sign the payment authorization, and a preview server had no Linux build. The other had pages that opened but only ever showed verification screens, and `diagnose` said everything was ready.

The single error is on purpose. Whoever drives a remote session should not learn about the host's engine, keys or network from a failure. But the host's operator is a different reader, and the host's own log said no more than the reply did. Now each `EGRESS_PREFLIGHT_FAILED` writes one line to the private runtime's `browser.log`: which stage failed and the real reason, such as the engine's own error, or which preflight check did not pass. The reply to the caller hasn't changed.

`co proxy share to <address>` used to accept a cut-off address and retry a host that could never answer. The only symptom was `CONNECTION_FAILED` on the other machine. Now it refuses anything that isn't `0x` plus 64 hex characters and says how many arrived, the same check `stop` and `diagnose` already made.

`co remote-browser diagnose` now says the two things that turned working sessions into verification pages. A service with no display runs the browser headless even when a window was asked for, and diagnose names that and the missing `DISPLAY`. It also prints the host's time zone, because pages read it. It can't say whether that matches where your traffic leaves from: the host doesn't know where your computer is, and finding out would mean asking an outside service. So it says so plainly and tells you to set `TZ` if the two differ. The checks and warnings now print for humans too, not only with `--json`.

Still open: `co deploy` doesn't install the WTF Browser engine on a Remote Browser host, and the daemon doesn't yet read the API key from the deployed env file.
