# co pcb

Check a circuit board made in KiCad, look at it, and pack the files a factory needs.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co pcb check board.kicad_pro               # schematic and board rules, as one list
co pcb picture board.kicad_pcb             # a 3D picture (--side bottom for the back)
co pcb pack board.kicad_pro --for jlcpcb   # the zip to upload, the parts list, the part positions
```

`co pcb` never changes the board and orders nothing.

## Setup

KiCad 10 or newer, the free board design program. `co` uses its command line, `kicad-cli`.

```bash
brew install --cask kicad                                                                  # macOS
winget install KiCad.KiCad                                                                 # Windows
sudo add-apt-repository ppa:kicad/kicad-10.0-releases && sudo apt install kicad            # Ubuntu
```

KiCad 9 is refused. Its command line cannot refill copper areas, so a board that was edited as text can reach the factory without its ground area.

Give any one of the project's `.kicad_pro`, `.kicad_pcb` or `.kicad_sch` files and the others are found beside it. With a schematic and no board yet, `check` reads the schematic alone.

## check

`errors` and `warnings` are totals, and `error_rules` and `warning_rules` say how often each rule was broken. `problems` holds the first five errors of each rule, with the parts and their place:

```json
{"severity": "error", "where": "board", "rule": "shorting_items", "problem": "Items shorting two nets (nets /D+ and VDD)",
 "at": ["Pad 1 [/D+] of C7 on F.Cu at 86.7675, 97.79 mm", "Track [VDD] on F.Cu, length 8.8900 mm at 86.36, 91.44 mm"]}
```

`--all` lists every error and warning. The rules are those saved in the project, so set the factory's limits in KiCad's Board Setup first. Problems that somebody excluded in KiCad are left out. Many `lib_...` warnings only mean that KiCad's part libraries are not set up on this computer.

KiCad files are text, so an agent can fix the file and run `check` again. Copper areas are refilled in memory for the check and for the zip.

## pack

`pack` runs the check, then writes three files into `order/` (or `--output`):

| File | What it is |
|---|---|
| `<board>-gerbers.zip` | every copper layer, solder mask, silkscreen, paste, outline and drill files: this is the upload |
| `<board>-parts.csv` | the parts list with JLCPCB's column names. Part numbers come from the schematic field `LCSC` (`--part-field` for another name) |
| `<board>-positions.csv` | where each part goes, for a factory that also places the parts |

JLCPCB takes the last two apart from the zip, so they stay beside it. Parts marked "do not populate" are left out of both.

The files are made even when errors remain. The answer holds the check's result, the board's size, its copper layers and its thickness, which the order form asks for. Compare them, and look at the turn of each part in the factory's own preview before paying.

## Limits

- It places no parts and draws no tracks. Start from a working board and change it.
- No quote and no order: JLCPCB reviews each application for its API.
- A picture shows parts only where KiCad's 3D models are installed.

Sources: [kicad-cli](https://docs.kicad.org/10.0/en/cli/cli.pdf), [JLCPCB: Gerber and drill files](https://jlcpcb.com/help/article/how-to-generate-gerber-and-drill-files-in-kicad-9), [JLCPCB: parts and positions](https://jlcpcb.com/help/article/how-to-generate-the-bom-and-centroid-file-from-kicad). Issue: [#4303](https://github.com/openonion/connectonion/issues/4303).
