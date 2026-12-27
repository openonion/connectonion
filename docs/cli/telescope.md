# co telescope

Find a target in tonight's sky, point a telescope at it, and take a picture.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co telescope devices                                  # telescopes and cameras on this network
co telescope find M42                                 # where it stands now, and when it is next up in the dark
co telescope find Jupiter --lat -33.87 --lon 151.21   # the same with no telescope
co telescope goto M42                                 # prints a preview
co telescope goto M42 --yes                           # points at it and follows it
co telescope photo --seconds 10 --output m42.fits     # takes one picture
co telescope stop                                     # stops at once
co telescope park                                     # back to its resting place, at once
```

## Setup

```bash
pip install 'connectonion[telescope]'
```

`co telescope` speaks [ASCOM Alpaca](https://ascom-standards.org/), the open standard that lets one program work with telescopes and cameras of many brands. A telescope on the same network is found by itself. The search takes a few seconds on every command, `stop` too. Give its address before you point it, and `stop` goes out at once:

```bash
co env set ALPACA_URL http://192.168.1.20:32323
```

Alpaca has no password and the library speaks plain http, so keep the telescope inside your own network.

A telescope whose driver only runs on Windows can join through the free ASCOM Remote program. For practice without a telescope, ASCOM publishes a [simulator](https://github.com/ASCOMInitiative/ASCOM.Alpaca.Simulators/releases) with a telescope and a camera.

## Targets

A name (`M42`, `"NGC 7293"`, `Vega`, `Jupiter`, `Moon`) or a place, as `--ra` and `--dec` in degrees, J2000. Names of stars and deep-sky objects are looked up at the Strasbourg astronomical data centre (CDS), the Moon and planets at NASA's Horizons, which gets the telescope's place rounded to a tenth of a degree. A place given as numbers works without the internet.

Catalogues print places for the year 2000, and the sky's grid has turned by about a third of a degree since. `co` converts between the two, and asks the telescope which one it uses.

## What goto refuses

- **A target within 20 degrees of the Sun.** Through a telescope the Sun can blind a person and destroy the camera. There is no option to go closer. In daylight the preview also warns that the telescope may sweep across the Sun on its way.
- **A target lower than 10 degrees**, below the horizon included. The answer says when it is next up in the dark.
- **A telescope whose clock is more than 20 minutes from this computer's.** It would point somewhere else than asked, and the distance from the Sun would mean nothing.

They also depend on the place set in the telescope, which `find` prints as `seen_from`. Only the display rounds coordinates to two decimal places. Calculations use the full precision. If that place is wrong, correct it in the telescope's own app. `park` moves at once and does not check for the Sun: in daylight, keep the telescope covered.

`goto` previews first: the target, its height, its distance from the Sun and the telescope. It is for the agent to judge: go on with `--yes`, or ask its user first. If the telescope is stopped on the way, `goto` ends with an error that says how far away it is.

## Pictures

`photo` writes a FITS file, the format astronomy programs open. It holds the camera's numbers unchanged. The answer gives the size and the darkest and brightest value: if the brightest is the most the camera can count, use fewer `--seconds`.

Not included: focusing, filters, domes, stacking pictures, and cameras that send three colours at once.

Sources: [alpyca](https://ascom-standards.org/alpyca/introduction.html), [Alpaca](https://ascom-standards.org/AlpacaDeveloper/Index.htm), [Sesame](https://vizier.cds.unistra.fr/doc/sesame.htx), [Horizons](https://ssd-api.jpl.nasa.gov/doc/horizons.html). Issue #4281.
