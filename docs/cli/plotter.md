# co plotter

Draw with a real pen on an [AxiDraw](https://axidraw.com), a machine that moves a pen over paper.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co plotter check card.svg                       # time, paper size, and what the pen would leave out
co plotter check card.svg --picture path.svg    # the pen's whole path, to look at
co plotter align                                # pen up, motors off: push the arm home and lay the paper
co plotter pen up                               # and down, to set the height of the pen
co plotter draw card.svg                        # preview
co plotter draw card.svg --yes                  # draw
co plotter pause                                # from any terminal; or press the button on the machine
co plotter resume card.svg --yes                # go on where the pen stopped
```

## Setup

```bash
python -m pip install https://cdn.evilmadscientist.com/dl/ad/public/AxiDraw_API.zip   # the maker's axicli
co env set AXIDRAW_MODEL a4
```

| `AXIDRAW_MODEL` | Machine | Reach |
|---|---|---|
| `a4` | V2, V3, SE/A4 | 300 x 218 mm |
| `a3` | V3/A3, SE/A3 | 430 x 297 mm |
| `xlx` | V3 XLX | 595 x 218 mm |
| `minikit` | MiniKit | 160 x 101.6 mm |
| `a1` | SE/A1 | 864 x 594 mm |
| `a2` | SE/A2 | 594 x 432 mm |
| `b6` | V3/B6 | 190 x 140 mm |

`--model` overrides the setting for one command. `check` needs no plotter.

## Lay the paper first

The machine cannot see the paper. It draws from the place where the arm stands when a drawing starts.

1. `co plotter align` lifts the pen and switches the motors off.
2. Push the arm by hand to its home corner.
3. Put the corner of the paper under the pen, with its long side along the long rail.
4. Set the pen with `co plotter pen down`, then `co plotter pen up`.

A page that is taller than it is wide is drawn turned a quarter anticlockwise.

## The file

An SVG whose `<svg>` tag has the size of the paper, such as `width="148mm" height="105mm"`. The pen follows the outline of each shape. `check` and the preview of `draw` list what goes wrong:

- **Text** in a `<text>` tag is not drawn. Turn it into paths first, for example in Inkscape with Path > Object to Path, or with its Hershey Text for letters made of single lines.
- **Bitmap images** are not drawn.
- **Lines outside the page** are cut off at its edge.
- **A page larger than the machine's reach** is drawn only as far as the arm goes.

## Pause and resume

`draw` waits until the drawing ends, which can take hours. If the command is cut off, the pen draws on, and `co plotter pause` still stops it. On Windows, use the button on the machine.

A paused drawing is kept in `card.progress.svg`, next to `card.svg`. `resume` removes that file when the drawing is finished. To give up, delete it.

Resume only with the same paper still in place. The machine counts its own steps, so the new lines miss the old ones when somebody moved the arm by hand or the power was off in between.

## Limits

One plotter at a time. Layers, speed, pen height and several copies are left at `axicli`'s own defaults. Bantam Tools' newer NextDraw machines have their own software, which this command does not use yet.

Sources: [AxiDraw command line](https://axidraw.com/doc/cli_api/), [NextDraw software](https://support.bantamtools.com/hc/en-us/articles/28809050405011). Issue: [#4275](https://github.com/openonion/connectonion/issues/4275).
