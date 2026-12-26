# The printer that was off said yes

*2026-12-26*

"Print the boarding pass" should be easy for an agent. macOS and most Linux systems include `lp`, a command that prints a file, so `co print` was going to be a preview in front of it.

We pointed `lp` at ippeveprinter, the test printer that comes with CUPS, switched that printer off, and printed one page. `lp` answered `request id is Home-7` and exited with 0. The printer's own state said it was printing, with no problem to report. It said so 38 seconds later too.

One line did know. Under the job, `lpstat` had written: "The printer may not exist or is unavailable at this time." It was there after 3 seconds.

So `co print` stays with the job for up to 10 seconds after sending it, and answers with that line:

```json
{"job": "Home-25", "status": "The printer may not exist or is unavailable at this time.",
 "reasons": "job-printing", "waiting": true}
```

The scanner had the same manners. `co scan` talks to it directly over eSCL, the protocol behind AirScan. We ran AirSane, an open eSCL server, and told its test scanner to report a paper jam. It answered HTTP 200 with an empty document, and our first version saved a PDF of 0 pages and called it done. Now every page is opened before it is saved. A jam ends in an error, or in a warning next to the pages that did come through.

```bash
co print boarding-pass.pdf --copies 1 --yes
co scan letter.pdf
```

Both commands are experimental and run on macOS and Linux. If your printer says yes and nothing comes out, write to aaron@openonion.ai with what `co print list` shows.
