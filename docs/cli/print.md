# co print and co scan

Print a file on your own printer, and scan a page to a file.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co print list                                # printers, and jobs that still wait
co print boarding-pass.pdf                   # shows the file, pages, copies and printer
co print boarding-pass.pdf --copies 1 --yes  # prints it
co print cancel Office-12                    # stops a job, at once

co scan list                                 # scanners on your network
co scan letter.pdf                           # the page on the glass, as a PDF
co scan contract.pdf --feeder --color gray   # the stack in the feeder, as one PDF
```

Without `--yes`, `co print` prints nothing on paper. The agent reads the preview and decides whether to go on or ask its user first.

## Setup

There is no account and no driver of ours. macOS and Linux for now; Windows is not supported yet.

- **Printing** uses `lp`, `lpstat`, `lpoptions` and `cancel`. macOS includes them. On Debian or Ubuntu: `sudo apt install cups`. Any printer that you can already print to works, and so does one on the same network that needs no driver (AirPrint, IPP Everywhere).
- **Scanning** needs nothing installed. The scanner must speak AirScan, also called eSCL, and be on the same network. Many network printers do. Some have it switched off in their own settings.

## Printing

PDF, PNG, JPEG and plain text. Save anything else as a PDF first.

- `--printer` takes a name from `co print list`. Without it, the computer's default printer is used.
- `--pages 1-3,5` prints part of a PDF.
- `--option` passes any [CUPS option](https://openprinting.github.io/cups/doc/options.html), such as `media=A4`, `sides=two-sided-long-edge` or `print-color-mode=monochrome`. Repeat it for more. A printer ignores an option that it does not know.

After `--yes`, `co print` watches the job for up to 10 seconds.

| Answer | What it means |
|---|---|
| `"waiting": false` | The printer took the whole job. The computer cannot see the paper. |
| `"waiting": true` | The job is still here. `status` holds the printing system's own words, such as "The printer may not exist or is unavailable at this time." |

A printer that is off or asleep still accepts a job: the computer keeps it and prints it later. If nobody wants that, `co print cancel` the job. Printing the same file again adds a second job: the preview lists jobs that already wait there as `already_waiting`. A printer whose state is `stopped` was paused; `cupsenable NAME` starts it again.

## Scanning

`co scan` saves one new file, ending in `.pdf` or `.jpg`, and never replaces one.

- `--scanner` takes a name from `co scan list`, or an address such as `192.168.1.20`. Without it, the only scanner on the network is used; with several, `co scan` names them and stops.
- `--feeder` scans one side of every page in the feeder into one PDF.
- `--color` is `color`, `gray` or `bw`. `--dpi` is 300 unless you say otherwise. A scanner that lacks the choice says what it has.

If a stack stops early, for example after a paper jam, the pages that came through are saved and the answer has a `warning`.

The scan covers the whole glass, so a small receipt has empty space around it.

## Limits

- `co scan list` finds scanners that are awake and answer on your own network. A scanner behind another router needs its address.
- Scanning goes over plain HTTP, as eSCL does on a home network. A scanner that only accepts HTTPS or a login does not work yet.
- Two-sided scanning is not here yet.

Sources: [CUPS printing options](https://openprinting.github.io/cups/doc/options.html), [eSCL as sane-airscan uses it](https://github.com/alexpevzner/sane-airscan), [multicast DNS, RFC 6762](https://www.rfc-editor.org/rfc/rfc6762). Issue [#4234](https://github.com/openonion/connectonion/issues/4234).
