"""Telescopes (#4281): point one at a target and take a picture, over the ASCOM Alpaca standard and its alpyca library."""

import sys
import time
from array import array
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import requests
import typer

from .api import ExperimentError, emit, group, mutation, own_server
from .sky import LOWEST, apart, height, precess, sidereal, sky, sun, target

telescope_app = group(
    "telescope",
    "Telescopes that speak ASCOM Alpaca: find a target in tonight's sky, point at it, take a picture, park.",
    "pip install 'connectonion\\[telescope]'. A telescope on this network is found by itself; for another one, or to skip "
    "the search, co env set ALPACA_URL http://<address>:<port>. No account",
    "find M42",
    writes="find and devices are read-only, goto previews until --yes, and photo, stop and park run at once.",
)
WHOLE = (1, 2)  # Alpaca's numbers for pictures made of whole numbers
SUN_LIMIT = 20  # degrees around the Sun where goto refuses to point
CLOCK_LIMIT = 5  # degrees that the telescope's idea of the sky may be turned from ours; 20 minutes of clock
NAME = typer.Argument(None, help="A name such as M42, 'NGC 7293', Vega, Jupiter or Moon; or give --ra and --dec")
RA = typer.Option(None, "--ra", min=0, max=360, help="Right ascension in degrees, J2000")
DEC = typer.Option(None, "--dec", min=-90, max=90, help="Declination in degrees, J2000")
DEVICE = typer.Option(None, "--device", help="Words from its name in co telescope devices, when there is more than one")


@contextmanager
def _alpaca():
    """The library, with its failures explained. Every device reports its own errors through it."""
    try:
        from alpaca import exceptions
    except ImportError:
        raise ExperimentError("The Alpaca library is not installed. Next: pip install 'connectonion[telescope]'") from None
    refusals = tuple(one for one in vars(exceptions).values() if isinstance(one, type) and issubclass(one, Exception))
    try:
        yield
    except requests.RequestException as error:
        raise ExperimentError(f"The telescope does not answer ({type(error).__name__}). Is it on, and on this network? "
                              "If it was moving, it may still be. Next: co telescope devices") from None
    except refusals as error:
        raise ExperimentError(f"The device refused: {getattr(error, 'message', error)} Next: co telescope devices") from None


def _devices() -> list:
    from alpaca import discovery, management

    from ....environment import load_environment, setting

    load_environment()
    if setting("ALPACA_URL"):
        scheme, server = own_server("ALPACA_URL").split("://")
        if scheme != "http":  # the library's list of devices speaks nothing else
            raise ExperimentError("ALPACA_URL must be an http:// address in your own network, because the Alpaca library does "
                                  "not use https. For a telescope elsewhere, join its network with a VPN. "
                                  "Next: co env set ALPACA_URL http://<address>:<port>")
        servers = [server]
    else:
        servers = discovery.search_ipv4(numquery=1, timeout=1)
    return [{"name": one["DeviceName"], "type": one["DeviceType"], "number": one["DeviceNumber"], "server": server}
            for server in servers for one in management.configureddevices(server)]


def _device(kind: str, words: Optional[str]):
    """The one telescope or camera that is meant, connected."""
    from alpaca import camera, telescope

    found = [one for one in _devices() if one["type"] == kind and (words or "").casefold() in one["name"].casefold()]
    if not found:
        raise ExperimentError(f"No {kind.lower()} {f'called {words} ' if words else ''}answered. Turn it on, on this network, or "
                              "give its address. Next: co env set ALPACA_URL http://<address>:<port>")
    if len(found) > 1:
        raise ExperimentError(f"More than one: {'; '.join(one['name'] for one in found)}. Give words from one name with "
                              "--device. Next: co telescope devices")
    device = {"Telescope": telescope.Telescope, "Camera": camera.Camera}[kind](found[0]["server"], found[0]["number"])
    if not device.Connected:
        device.Connected = True
    return device


@telescope_app.command("devices", epilog="Example: co telescope devices")
@_alpaca()
def telescope_devices():
    """List the Alpaca devices on this network: telescopes, cameras, focusers and others, with their addresses. Read-only."""
    emit(_devices())


@telescope_app.command("find", epilog="Example: co telescope find M42  |  co telescope find Jupiter --lat -33.87 --lon 151.21")
@_alpaca()
def telescope_find(
    name: Optional[str] = NAME, ra: Optional[float] = RA, dec: Optional[float] = DEC,
    lat: Optional[float] = typer.Option(None, min=-90, max=90, help="Latitude of the place; by default the telescope's"),
    lon: Optional[float] = typer.Option(None, min=-180, max=180, help="Longitude of the place"),
    device: Optional[str] = DEVICE,
):
    """Say where a target stands in the sky now, and when it is next up in the dark. Read-only."""
    if lat is None or lon is None:
        mount = _device("Telescope", device)
        lat, lon = mount.SiteLatitude, mount.SiteLongitude
    label, spot = target(name, ra, dec, (lat, lon), now := time.time())
    emit({"target": label, **sky(spot, (lat, lon), now), "seen_from": {"lat": round(lat, 2), "lon": round(lon, 2)}})


def _refuse_bad_targets(label: str, now: dict) -> None:
    if now["degrees_from_sun"] < SUN_LIMIT:
        raise ExperimentError(f"Refused: {label} is {now['degrees_from_sun']} degrees from the Sun. A telescope near the Sun can "
                              f"blind a person and destroy the camera, and nothing closer than {SUN_LIMIT} degrees "
                              "is allowed. Next: co telescope find <another target>")
    if now["altitude"] < LOWEST:
        window = now["next_dark_and_up"]
        when = f"up in the dark from {window['from']} to {window['to']}" if window else "not up in the dark in the next day"
        raise ExperimentError(f"{label} is too low now: {now['altitude']} degrees, and {LOWEST} is the lowest allowed. It is "
                              f"{when}. Next: co telescope find <another target>")


def _refuse_wrong_clock(mount, lon: float, now: float) -> None:
    """The telescope finds a target with its own clock. One that is hours off would point somewhere else, the Sun included."""
    off = (mount.SiderealTime * 15 - sidereal(lon, now) + 180) % 360 - 180
    if abs(off) > CLOCK_LIMIT:
        raise ExperimentError(f"The clocks of the telescope and of this computer are {abs(off) / 15:.1f} hours apart, so the "
                              "telescope would point somewhere else, and the distance from the Sun cannot be trusted. "
                              "Next: set date, time and time zone in the telescope's own app and on this computer")


def _finish(mount, done) -> None:
    """Wait for a move. Ctrl-C stops the telescope too."""
    deadline = time.monotonic() + 600
    try:
        while not done():
            if time.monotonic() > deadline:
                raise ExperimentError("The telescope is still moving after 10 minutes. Next: co telescope stop")
            time.sleep(1)
    except KeyboardInterrupt:
        mount.AbortSlew()
        raise


@telescope_app.command("goto", epilog="Example: co telescope goto M42 --yes  |  co telescope goto --ra 83.82 --dec -5.39 --yes")
@_alpaca()
def telescope_goto(
    name: Optional[str] = NAME, ra: Optional[float] = RA, dec: Optional[float] = DEC, device: Optional[str] = DEVICE,
    yes: bool = typer.Option(False, help="Move the telescope; otherwise preview"),
):
    """Point the telescope at a target and follow it. Starts to move only with --yes. Refuses a target near the Sun or too low."""
    mount = _device("Telescope", device)
    place, now = (mount.SiteLatitude, mount.SiteLongitude), time.time()
    label, spot = target(name, ra, dec, place, now)
    seen = sky(spot, place, now)
    _refuse_bad_targets(label, seen)
    _refuse_wrong_clock(mount, place[1], now)
    daylight = height(*sun(now), *place, now)[0] > 0
    note = "The telescope turns by motor, so nothing and nobody may be in its way. co telescope stop stops it at once." + (
        " The Sun is up and the telescope may sweep across it on the way: keep it covered until it has arrived." if daylight else "")
    approximate = tuple(round(value, 2) for value in place)
    if not mutation(yes, "Point the telescope", {**seen, "seen_from": approximate}, {"telescope": mount.Name, "target": label}, note):
        return
    if mount.AtPark:
        mount.Unpark()
    mount.Tracking = True
    # Some telescopes count in J2000, most in today's coordinates.
    aim = precess(*spot, now, back=True) if mount.EquatorialSystem == 2 else spot
    mount.SlewToCoordinatesAsync(aim[0] / 15, aim[1])
    _finish(mount, lambda: not mount.Slewing)
    off = apart(aim, (mount.RightAscension * 15, mount.Declination))
    if off > 1 or not mount.Tracking:
        raise ExperimentError(f"The telescope was stopped {off:.1f} degrees away from {label} or does not follow it. "
                              "Next: find out what, then repeat the command")
    emit({"pointing_at": label, "off_by_degrees": round(off, 3), "next": "co telescope photo --seconds 10 --output photo.fits"})


@telescope_app.command("stop", epilog="Example: co telescope stop")
@_alpaca()
def telescope_stop(device: Optional[str] = DEVICE):
    """Stops the telescope at once: the move it is making, and following the sky."""
    mount = _device("Telescope", device)
    if not mount.AtPark:  # a parked telescope refuses both
        mount.AbortSlew()
        mount.Tracking = False
    emit({"stopped": not mount.Slewing, "parked": mount.AtPark})


@telescope_app.command("park", epilog="Example: co telescope park")
@_alpaca()
def telescope_park(device: Optional[str] = DEVICE):
    """Starts the move to the telescope's resting place at once, and waits for it. The next goto takes it out again.

    The way there is not checked for the Sun, so in daylight keep the telescope covered.
    """
    mount = _device("Telescope", device)
    mount.Park()
    _finish(mount, lambda: mount.AtPark)
    emit({"parked": True})


def _fits(picture: list, whole: bool, cards: dict) -> bytes:
    """The file every astronomy program opens: header lines of 80 letters, then the numbers row by row, big end first."""
    pixels = array("i" if whole else "d", (value for row in zip(*picture) for value in row))
    if sys.byteorder == "little":
        pixels.byteswap()
    cards = {"BITPIX": 32 if whole else -64, "NAXIS": 2, "NAXIS1": len(picture), "NAXIS2": len(picture[0]), **cards}
    lines = [f"{'SIMPLE':8}= {'T':>20}"] + [f"{name:8}= " + (f"'{value:8}'" if isinstance(value, str) else f"{value:>20}")
                                            for name, value in cards.items()] + ["END"]
    head, body = "".join(line.ljust(80) for line in lines).encode("ascii"), pixels.tobytes()
    return head + b" " * (-len(head) % 2880) + body + b"\0" * (-len(body) % 2880)


@telescope_app.command("photo", epilog="Example: co telescope photo --seconds 10 --output m42.fits")
@_alpaca()
def telescope_photo(
    output: Path = typer.Option(..., "--output", "-o", help="New .fits file"),
    seconds: float = typer.Option(10, "--seconds", min=0.001, max=3600, help="How long the camera collects light"),
    device: Optional[str] = DEVICE,
):
    """Take one picture with the telescope's camera. Writes a new FITS file at once and prints its size and brightness."""
    if output.suffix.lower() not in (".fits", ".fit") or output.exists() or not output.absolute().parent.is_dir():
        raise ExperimentError(f"--output must be a new .fits file in a folder that exists, and {output} is not. "
                              "Next: co telescope photo --help")
    camera = _device("Camera", device)
    began = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    camera.StartExposure(seconds, True)
    time.sleep(seconds)
    deadline = time.monotonic() + 120
    while not camera.ImageReady:
        if time.monotonic() > deadline:
            raise ExperimentError("The camera has no picture 2 minutes after the exposure. Next: co telescope photo again")
        time.sleep(0.5)
    picture, about = camera.ImageArray, camera.ImageArrayInfo
    if about.Rank != 2:
        raise ExperimentError("This camera sends three colours at once, which cannot be saved yet. Next: write to aaron@openonion.ai")
    output.write_bytes(_fits(picture, about.ImageElementType in WHOLE, {
        "DATE-OBS": began, "EXPTIME": seconds, "INSTRUME": camera.Name[:60].replace("'", " "), "ROWORDER": "TOP-DOWN"}))
    emit({"saved": str(output), "width": len(picture), "height": len(picture[0]),
          "darkest": min(map(min, picture)), "brightest": max(map(max, picture))})
