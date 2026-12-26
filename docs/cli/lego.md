# co lego

Run a Python program on a LEGO hub with motors and sensors, read what it prints, and stop it.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co lego hubs                              # hubs that are on, and which firmware they have
co lego check robot.py                    # compile it, without a hub
co lego run robot.py --seconds 20         # preview
co lego run robot.py --seconds 20 --yes   # send it, run it, print what it prints
co lego stop                              # from any terminal
```

`co lego` uses [Pybricks](https://pybricks.com). LEGO did not make or approve this command.

## Setup

The hub needs Pybricks firmware, which takes the place of LEGO's own. `co` never changes the firmware. A person does it once, in the browser, with [Pybricks' steps](https://pybricks.com/learn/getting-started/install-pybricks/). The same page explains how to restore LEGO's firmware.

```bash
pip install 'connectonion[lego]'
co lego hubs
```

It works over Bluetooth with the Move, City, Technic, Prime, Inventor and Essential hubs. The EV3 connects by USB, which this command does not do yet.

## A program

Programs are written with the [pybricks library](https://docs.pybricks.com):

```python
from pybricks.pupdevices import Motor
from pybricks.parameters import Port

motor = Motor(Port.A)
motor.run_target(500, 90)
print("angle", motor.angle())
```

`run` prints the program's own lines as they arrive, then one line of JSON:

```
angle 90
{"ended": "by itself", "hub": "Rover"}
```

`ended` is `by itself`, `time limit` or `stopped`. When the program failed on the hub, `error` names why, and the traceback stands above it. Files that the program imports from its own folder are sent along.

With more than one hub switched on, name one with `--hub`.

## How a robot is stopped

`run` always has a time limit, 30 seconds unless `--seconds` says otherwise. The program and its motors stop at the limit, on `co lego stop`, on Ctrl-C, and when the command is asked to end.

One case is out of reach. When the connection breaks, or the command is killed at once (`kill -9`), the hub goes on with its program, and it cannot be found by Bluetooth again until that program ends. Then only the button on the hub stops it. To cover that case, give a program that drives around an end of its own.

Sources: [pybricksdev](https://pypi.org/project/pybricksdev), [Pybricks documentation](https://docs.pybricks.com), [LEGO's SPIKE Prime protocol](https://lego.github.io/spike-prime-docs/connect.html). Issue: [#4282](https://github.com/openonion/connectonion/issues/4282).
