"""Opentrons lab robots (#4311): try a program in the maker's simulator, then run it on a robot in the same room."""

import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Optional

import httpx
import typer

from .api import ExperimentError, emit, group, mutation, own_server, request, segment

opentrons_app = group(
    "opentrons",
    "a lab robot that pipettes: try a program in the simulator, then run it.",
    "for simulate, Opentrons' own package: uv tool install opentrons (Flex) or uv tool install 'opentrons<9.1' (OT-2). "
    "For a robot, co env set OPENTRONS_URL http://<its address>:31950. Keep the robot on a private network: by default "
    "it takes orders from anyone who can reach it. co checks trays and motion and knows nothing about which liquids are "
    "safe to mix",
    "simulate rainbow.py",
    writes="Moves a real robot: run and resume preview until --yes, pause and stop act at once. None of them replaces "
           "the Flex's emergency stop button or the OT-2's power switch.",
)

PROGRAM = typer.Argument(..., help="The protocol, a Python file for the Opentrons API")
OVER = {"idle", "stopped", "succeeded", "failed"}  # every other run status means that the robot is in use
BUTTON = "If it must stop now, press the Flex's emergency stop button, or switch the OT-2 off."


def _program(path: str) -> Path:
    file = Path(path).expanduser()
    if not file.is_file():
        raise ExperimentError(f"{path}: no such file. Next: check the path")
    if file.suffix != ".py":
        raise ExperimentError(f"{path} is not a Python file. Next: give the protocol's .py file")
    return file


def _reason(said: str) -> str:
    """The simulator's last line is the reason. A program that Python cannot even read has its line number further up."""
    lines = [line.strip() for line in said.splitlines() if line.strip()]
    last = lines[-1] if lines else "no reason given"
    if "designed for an OT-2" in last:
        return ("This program is for an OT-2, and the installed simulator only knows the Flex.\n"
                "Next: uv tool install --force 'opentrons<9.1'")
    number = re.findall(r"line (\d+)", said) if re.match(r"(Syntax|Indentation|Tab)Error", last) else []
    place = f"line {number[-1]}: " if number else ""
    return f"The program fails at {place}{last}\nNext: fix it and run co opentrons simulate again"


@opentrons_app.command("simulate", epilog="Example: co opentrons simulate rainbow.py")
def simulate(
    program: str = PROGRAM,
    labware: Optional[str] = typer.Option(None, help="A folder with your own labware definitions, as .json files"),
    limit: int = typer.Option(60, "--limit", "-n", min=1, help="How many steps to print; the total is always told"),
):
    """List the steps of a program in words, or the line that fails and why. Runs on this computer, with no robot."""
    file, simulator = _program(program), shutil.which("opentrons_simulate")
    if not simulator:
        raise ExperimentError("Opentrons' simulator is not installed. Next: uv tool install opentrons (for a Flex) or "
                              "uv tool install 'opentrons<9.1' (for an OT-2)")
    folder = ["-L", str(Path(labware).expanduser())] if labware else []
    done = subprocess.run([simulator, *folder, str(file)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if done.returncode:
        raise ExperimentError(_reason(done.stderr))
    steps = [line.replace("\t", "  ") for line in done.stdout.splitlines() if line.strip()]
    emit({"program": file.name, "ok": True, "steps": len(steps), "log": steps[:limit]})


def _robot(path: str, timeout: float = 5, **kwargs):
    """One request to the robot, with the failures a lab meets explained. A stop that hangs must say so soon."""
    address = own_server("OPENTRONS_URL")
    try:
        return request(f"{address}/{path}", headers={"Opentrons-Version": "*"}, timeout=timeout, **kwargs)
    except (httpx.ConnectError, httpx.ConnectTimeout):
        raise ExperimentError("The robot is not answering at OPENTRONS_URL. Check that it is on and on the same network as "
                              f"this computer. {BUTTON}\nNext: co env set OPENTRONS_URL http://<address>:31950") from None
    except httpx.TransportError as error:
        raise ExperimentError(f"The robot went silent ({type(error).__name__}), so nobody knows whether it did this. "
                              f"{BUTTON}\nNext: co opentrons status") from None


def _last_run() -> Optional[dict]:
    """The run the robot is busy with, or the last one it did. None after a restart."""
    runs = _robot("runs")
    link = (runs.get("links", {}).get("current") or {}).get("href", "")
    return next((one for one in runs["data"] if link.endswith("/" + one["id"])), None)


def _tools(run: Optional[dict]) -> dict:
    """The attached tools. Asking the robot makes it scan them again, and in the middle of a program it then forgets
    that it holds a tip and fails. So while one runs, only the tools that the program itself loaded are told."""
    if run and run["status"] not in OVER:
        return {one["mount"]: one["pipetteName"] for one in run["pipettes"]}
    return {one["mount"]: one.get("instrumentName") or one["instrumentModel"] for one in _robot("instruments", timeout=30)["data"]
            if one.get("ok")}


def _state() -> dict:
    health, door, run = _robot("health"), _robot("robot/door/status")["data"], _last_run()
    # Only the Flex can say how its emergency stop is; an OT-2 refuses the question.
    flex = health["robot_model"].startswith("OT-3")
    return {
        "robot": health["name"], "model": "Flex" if flex else health["robot_model"], "software": health["api_version"],
        "tools": _tools(run), "door": door["status"], "door_must_be_closed": door["doorRequiredClosedForProtocol"],
        "emergency_stop": _robot("robot/control/estopStatus")["data"]["status"] if flex else "not reported",
        "last_run": run and {"id": run["id"], "protocol": run.get("protocolId"), **_outcome(run)},
    }


def _outcome(run: dict) -> dict:
    return {"status": run["status"], "errors": [one["detail"] for one in run["errors"]]}


@opentrons_app.command("status", epilog="Example: co opentrons status")
def status():
    """Tell how the robot is: attached tools, door, emergency stop, and how its last program stands. Read-only."""
    emit(_state())


def _place(location, names: dict) -> str:
    """Where a tray goes: a slot on the deck, or on top of another tray or module."""
    if isinstance(location, str):
        return location
    slot = location.get("slotName") or location.get("addressableAreaName")
    return slot or "on " + names.get(location.get("labwareId") or location.get("moduleId"), "another part")


def _plan(analysis: dict) -> dict:
    """What a person has to set up and what the robot will use, from the robot's own analysis."""
    commands, names, places, trays, liquids, waits = analysis["commands"], {}, {}, [], [], []
    kinds = {one["id"]: one["displayName"] for one in analysis.get("liquids", [])}
    for command in commands:
        kind, params, result = command["commandType"], command["params"], command.get("result") or {}
        if kind in ("loadLabware", "loadModule"):
            name = params.get("displayName") or params.get("loadName") or params.get("model")
            key = result.get("labwareId") or result.get("moduleId")
            names[key], places[key] = name, _place(params["location"], names)
            trays.append({"what": name, "where": places[key]})
        elif kind == "loadLiquid":
            wells = params["volumeByWell"]
            liquids.append({"liquid": kinds.get(params["liquidId"], "empty"), "where": places.get(params["labwareId"]),
                            "ul": wells})
        elif kind in ("waitForResume", "pause"):
            waits.append(params.get("message") or "no message")
    return {"steps": len(commands), "tools": {one["mount"]: one["pipetteName"] for one in analysis["pipettes"]},
            "set_up_by_hand": trays, "liquids": liquids, "waits_for_resume": waits}


def _analysis(protocol: str) -> dict:
    """The robot's own check of a program. It starts at the upload and takes seconds to a few minutes."""
    for _ in range(120):
        found = _robot(f"protocols/{segment(protocol)}/analyses", timeout=30)["data"]
        if found and found[-1]["status"] == "completed":
            if found[-1]["errors"]:
                raise ExperimentError(f"The robot's own check refuses {protocol}: {found[-1]['errors'][0]['detail']}\n"
                                      "Next: fix the program, then co opentrons upload <file.py>")
            return found[-1]
        time.sleep(1)
    raise ExperimentError(f"The robot is still checking {protocol}. Next: co opentrons run {protocol}")


@opentrons_app.command("upload", epilog="Example: co opentrons upload rainbow.py")
def upload(program: str = PROGRAM):
    """Store a program on the robot, which checks it too, and print its id for co opentrons run. Uploads at once, moves nothing."""
    file = _program(program)
    sent = _robot("protocols", timeout=60, method="POST", files=[("files", (file.name, file.read_bytes()))])["data"]
    emit({"protocol": sent["id"], "program": file.name, **_plan(_analysis(sent["id"])), "next": f"co opentrons run {sent['id']}"})


def _not_ready(state: dict, plan: dict) -> list:
    if state["last_run"] and state["last_run"]["status"] not in OVER:
        return [f"The robot is busy: a program is {state['last_run']['status']}. co opentrons stop ends it."]
    reasons = []
    for mount, needed in plan["tools"].items():
        attached = state["tools"].get(mount)
        # An OT-2 also runs a program written for the older version of a pipette, and refuses a wrong one itself.
        if not attached or (state["model"] == "Flex" and attached != needed):
            reasons.append(f"The {mount} arm needs {needed} and has {attached or 'nothing'}.")
    if state["door"] == "open" and state["door_must_be_closed"]:
        reasons.append("The door is open.")
    if state["emergency_stop"] not in ("disengaged", "not reported"):
        reasons.append(f"The emergency stop is {state['emergency_stop']}: release it and reset it on the robot's screen.")
    return reasons


def _act(run: str, action: str) -> dict:
    """Send play, pause or stop, and read back what the robot made of it."""
    _robot(f"runs/{run}/actions", method="POST", body={"data": {"actionType": action}})
    for _ in range(10):
        time.sleep(1)
        now = _robot(f"runs/{run}")["data"]
        if now["status"] not in ("idle", "stop-requested", "finishing"):
            break
    return {"run": run, **_outcome(now), "next": "co opentrons status"}


@opentrons_app.command("run", epilog="Example: co opentrons run 57cea213-3efd-4013-b2d5-47cbf5a2d689 --yes")
def run(protocol: str = typer.Argument(..., help="The id that co opentrons upload printed"),
        yes: bool = typer.Option(False, "--yes", help="Start the robot now")):
    """Show the trays, liquids and tools a program needs and whether the robot is ready. Starts it with --yes."""
    plan, state = _plan(_analysis(protocol)), _state()
    missing = _not_ready(state, plan)
    if yes and missing:
        raise ExperimentError(f"The robot is not ready. {' '.join(missing)}\nNext: put that right, then co opentrons run {protocol}")
    target = {"robot": state["robot"], "protocol": protocol, "not_ready": missing}
    note = ("The arm moves with force as soon as it starts. The robot does not see whether each tray is where the list says, "
            "or what is in it: a person has to have set it up. co opentrons pause holds it and co opentrons stop ends it.")
    if not mutation(yes, "run this program on the robot", plan, target=target, note=note):
        return
    made = _robot("runs", method="POST", body={"data": {"protocolId": protocol}})["data"]
    emit(_act(made["id"], "play"))


def _busy() -> dict:
    found = _last_run()
    if not found or found["status"] in OVER:
        raise ExperimentError("The robot is not running anything. Next: co opentrons status")
    return found


@opentrons_app.command("pause", epilog="Example: co opentrons pause")
def pause():
    """Hold the running program, at once and without asking. Stops the arm until co opentrons resume."""
    emit(_act(_busy()["id"], "pause"))


@opentrons_app.command("resume", epilog="Example: co opentrons resume --yes")
def resume(yes: bool = typer.Option(False, "--yes", help="Let the robot move again now")):
    """Go on with a paused program. Starts the robot moving again with --yes."""
    found = _busy()
    if mutation(yes, "go on with the paused program", {"status": found["status"]}, target={"run": found["id"]},
                note="The arm moves again at once. Whoever paused it may still have their hands inside."):
        emit(_act(found["id"], "play"))


@opentrons_app.command("stop", epilog="Example: co opentrons stop")
def stop():
    """End the running program for good. Stops at once, without asking. In danger, use the robot's own button or switch."""
    emit(_act(_busy()["id"], "stop"))
