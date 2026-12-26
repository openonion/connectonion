# co opentrons

Try a program for an Opentrons lab robot in the maker's simulator, then run it on the robot.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co opentrons simulate rainbow.py          # every step in words, or the line that fails; no robot needed
co opentrons status                       # attached tools, door, emergency stop, the last program
co opentrons upload rainbow.py            # the robot checks it too, and gives it an id
co opentrons run <protocol-id>            # preview: trays, liquids, tools, and what is not ready
co opentrons run <protocol-id> --yes      # starts it
co opentrons pause                        # at once
co opentrons resume --yes
co opentrons stop                         # at once, for good
```

## Setup

The simulator is Opentrons' own package. Which version depends on the robot:

```bash
uv tool install opentrons            # Flex
uv tool install 'opentrons<9.1'      # OT-2: later versions refuse its programs
```

For a robot, find its address in the Opentrons app and save it. Both must be on the same network:

```bash
co env set OPENTRONS_URL http://192.168.1.50:31950
```

## simulate

It prints the steps in Opentrons' own words, 60 at most (`--limit`), and the total. A program that fails names the line:

```
The program fails at ProtocolCommandFailedError [line 10]: ... Labware nest_12_reservoir_15ml is already present at slotName=<DeckSlotName.SLOT_D2: 'D2'>.
```

A protocol is ordinary Python and runs on this computer, so read one from a stranger before simulating it. `--labware <folder>` adds your own tray definitions.

## run

The preview comes from the robot's own check of the program:

- `set_up_by_hand`: each tray and module, and the slot it goes in
- `liquids`: what the program says is in which well, in microlitres
- `tools`: the pipette each arm needs
- `waits_for_resume`: messages at which the program stops and waits for somebody
- `not_ready`: a missing tool, an open door, a pressed emergency stop, a program that is still running

With `--yes`, anything in `not_ready` stops it before it starts. The agent judges whether to ask its user first. An open door in the middle of a program holds the robot, and `status` then says `blocked-by-open-door`.

## Safety

- The arm moves with force. Use the Flex's emergency stop button or the OT-2's power switch in danger. `co opentrons stop` goes over the network and does not replace them: when the robot does not answer within 5 seconds, it says so.
- The robot does not see whether a tray is in the right slot, or what is in it.
- `co` knows nothing about which liquids are safe to mix.
- Unless sign-in was set up on the robot, everyone on its network can start and stop it. Keep it on a private network.

While a program runs, `status` lists only the tools that program loaded. Asking the robot for all its tools makes it scan them again, which can end the running program.

Not included: changing calibration, choosing a program's run-time values, and sending single moves.

Sources: [HTTP API](https://docs.opentrons.com/http/api_reference.html), [simulator](https://docs.opentrons.com/python-api/reference/execute-simulate/). Issue: [#4311](https://github.com/openonion/connectonion/issues/4311).
