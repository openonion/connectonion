"""co gamepad (#4357): a short question answered with a button of a game controller, through SDL as pygame-ce ships it."""

import os
import sys
import time

import typer

from .api import ExperimentError, emit, group

gamepad_app = group(
    "gamepad",
    "Game controller: ask the user a short question, answered with a button. A is yes, B is no.",
    "pip install 'connectonion\\[gamepad]', then connect an Xbox, PlayStation or Switch controller to this computer "
    "by USB or Bluetooth",
    'ask "Merge the notes into one file?"',
    writes="Read-only: it reads buttons and makes the controller buzz.",
)

BUTTONS = "A B X Y".split()  # SDL's first four, by the letter printed on the button
SHAPES = dict(zip(BUTTONS, "cross circle square triangle".split()))  # the same places on a PlayStation controller
QUIET = 1.0      # seconds a controller must lie still before a question, so that a game never answers
TOGETHER = 0.3   # a second button within this time makes the answer unclear
PUSHED = 20_000  # of 32,767: further than a worn stick drifts by itself


def _pygame():
    # No window, and buttons that count while another window is in front.
    os.environ.update(SDL_VIDEODRIVER="dummy", SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS="1", PYGAME_HIDE_SUPPORT_PROMPT="1",
                      SDL_GAMECONTROLLER_USE_BUTTON_LABELS="1")
    try:
        import pygame
    except ImportError:
        raise ExperimentError("Controllers need a package. Next: pip install 'connectonion[gamepad]'") from None
    from pygame._sdl2 import controller

    pygame.display.init()
    pygame.joystick.init()
    controller.init()
    return pygame, controller


def _events(pygame, seconds: float):
    """What the controllers report during this time, as it happens."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        yield from pygame.event.get()
        time.sleep(0.005)


def _open(pygame, controller) -> list:
    """Every controller SDL knows the buttons of. They must stay open to report anything."""
    found = [controller.Controller(number) for number in range(controller.get_count()) if controller.is_controller(number)]
    if not found:
        raise ExperimentError("No game controller is connected. Next: turn one on or plug it in, then co gamepad list")
    pygame.event.get()  # what was pressed before now answers nothing
    return found


def _answers(maps: list) -> dict:
    """{button: word}, from A=yes B=no."""
    answers = {}
    for one in maps:
        button, _, word = one.partition("=")
        if button.upper() not in BUTTONS or not word.strip() or button.upper() in answers:
            raise ExperimentError(f"--map {one}: give each of A, B, X and Y one word, such as A=yes. "
                                  "Next: co gamepad ask --help")
        answers[button.upper()] = word.strip()
    return answers


def _pushed(pads: list) -> bool:
    """Whether a stick or a trigger is held now. Holding one still, as in a racing game, makes no event."""
    return any(pad.attached() and abs(pad.get_axis(axis)) > PUSHED for pad in pads for axis in range(6))


def _in_use(pygame, pads: list) -> bool:
    return any(event.type == pygame.CONTROLLERBUTTONDOWN or _pushed(pads) for event in _events(pygame, QUIET)) or _pushed(pads)


def _wait(pygame, pads: list, answers: dict, seconds: int) -> tuple:
    """(the answer or unclear, why it is unclear). The first press ends the question after a moment for a second one."""
    end, pressed = time.monotonic() + seconds, []
    while time.monotonic() < end:
        for event in pygame.event.get():
            if event.type == pygame.CONTROLLERDEVICEREMOVED:
                return "unclear", "The controller was disconnected."
            if event.type == pygame.CONTROLLERBUTTONDOWN:
                pressed.append(event.button)
                end = time.monotonic() + TOGETHER if len(pressed) == 1 else end
        time.sleep(0.005)
    if not pressed:
        return "unclear", f"No button was pressed in {seconds} seconds."
    if len(pressed) > 1 or _pushed(pads):
        return "unclear", "Two buttons, or a button and a stick, were pressed at once."
    name = BUTTONS[pressed[0]] if pressed[0] < len(BUTTONS) else "Another button"
    return (answers[name], "") if name in answers else ("unclear", f"{name} was pressed, which means nothing here.")


@gamepad_app.command("list", epilog="Example: co gamepad list")
def list_controllers():
    """List the connected controllers, their battery, and whether their buttons are known. Read-only."""
    pygame, controller = _pygame()
    sticks = [pygame.joystick.Joystick(number) for number in range(pygame.joystick.get_count())]
    emit([{"name": stick.get_name(), "battery": stick.get_power_level(), "buttons_known": controller.is_controller(number)}
          for number, stick in enumerate(sticks)])


@gamepad_app.command("ask", epilog='Example: co gamepad ask "Merge the notes into one file?"  |  '
                                   'co gamepad ask "Which logo?" --map A=red --map B=blue --map X=neither')
def ask(question: str = typer.Argument(..., help="One short question, shown in this terminal"),
        maps: list[str] = typer.Option(["A=yes", "B=no"], "--map", "-m", help="What a button means; repeat for A, B, X and Y"),
        seconds: int = typer.Option(20, min=1, max=20, help="How long the question stays open")):
    """Buzz the controller, show a question and wait for one button. Prints yes, no or unclear, or the words from --map. Read-only.

    unclear is the answer when nobody presses, two buttons go down at once, or the controller is already in use, for
    example in a game; the reason is on stderr. The user sees the question only if they can see this terminal.
    """
    answers = _answers(maps)
    pygame, controller = _pygame()
    pads = _open(pygame, controller)
    if _in_use(pygame, pads):
        print("The controller is in use, so the question was not asked.", file=sys.stderr)
        print("unclear")
        return
    keys = ", ".join(f"{button} ({SHAPES[button]}) = {word}" for button, word in answers.items())
    print(f"{question}\n{keys}. {seconds} seconds.", file=sys.stderr, flush=True)
    for pad in pads:
        pad.rumble(0.6, 0.6, 400)
    answer, why = _wait(pygame, pads, answers, seconds)
    if why:
        print(why, file=sys.stderr)
    print(answer)


@gamepad_app.command("test", epilog="Example: co gamepad test --seconds 15")
def test(seconds: int = typer.Option(10, min=1, max=60, help="How long to listen")):
    """Buzz the controller, then print each of A, B, X and Y as it is pressed, to check that the names fit. Read-only."""
    pygame, controller = _pygame()
    pads = _open(pygame, controller)
    print(f"Press A, B, X and Y. {seconds} seconds.", file=sys.stderr, flush=True)
    for pad in pads:
        pad.rumble(0.6, 0.6, 400)
    for event in _events(pygame, seconds):
        if event.type == pygame.CONTROLLERBUTTONDOWN and event.button < len(BUTTONS):
            emit({"button": BUTTONS[event.button], "playstation": SHAPES[BUTTONS[event.button]]})
            sys.stdout.flush()
