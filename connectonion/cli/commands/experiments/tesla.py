"""co tesla (#4203): read a Tesla, and run a few commands on it.

Reads go through Tesla's Fleet API. Commands go through Tesla's own tesla-control program, because the car only takes
commands signed with a key its owner approved. Both use the user's own Tesla developer app: nothing passes through
ConnectOnion.
"""

import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, urlencode, urlparse

import typer

from ...typer_groups import _OneSuggestion
from .api import (CONTACT, ISSUES, ExperimentError, cache_name, emit, forget_token, key, mutation, request, segment,
                  with_cached_token)

SETUP = "https://github.com/openonion/connectonion/blob/main/docs/cli/experimental-integrations.md#tesla"
SCOPES = "openid offline_access vehicle_device_data vehicle_cmds vehicle_charging_cmds"
# Each region is a separate service: (Fleet API, sign-in page, token endpoint).
REGIONS = {
    "na": ("https://fleet-api.prd.na.vn.cloud.tesla.com", "https://auth.tesla.com/oauth2/v3/authorize",
           "https://fleet-auth.prd.vn.cloud.tesla.com/oauth2/v3/token"),
    "eu": ("https://fleet-api.prd.eu.vn.cloud.tesla.com", "https://auth.tesla.com/oauth2/v3/authorize",
           "https://fleet-auth.prd.vn.cloud.tesla.com/oauth2/v3/token"),
    "cn": ("https://fleet-api.prd.cn.vn.cloud.tesla.cn", "https://auth.tesla.cn/oauth2/v3/authorize",
           "https://auth.tesla.cn/oauth2/v3/token"),
}
OPENINGS = {"df": "driver front door", "pf": "passenger front door", "dr": "driver rear door",
            "pr": "passenger rear door", "ft": "front trunk", "rt": "rear trunk"}

tesla_app = typer.Typer(
    cls=_OneSuggestion,
    no_args_is_help=True,
    help="Experimental: check a Tesla's battery, charging, climate and doors, warm it up, set its charging, and lock "
         f"it. Problems? Write to {CONTACT} or open {ISSUES}. Commands preview until --yes, then read the car back. "
         "Nothing here unlocks, opens or starts the car. Setup: once, make your own app at developer.tesla.com, with a "
         "web domain of yours. Save TESLA_CLIENT_ID, TESLA_CLIENT_SECRET (--secret) and TESLA_DOMAIN with co env set, "
         "then co tesla register and co tesla connect. Commands also need TESLA_KEY_FILE and Tesla's tesla-control "
         f"program (macOS or Linux). Step by step: {SETUP}. Tesla bills your app: about 0.2 US cents a read, 0.1 a "
         "command and 2 a wake-up, with $10 a month free.",
    short_help="Experimental: check a Tesla's battery and doors, warm it up, set its charging, and lock it.",
    epilog="Example: co tesla status  |  co tesla charge limit 80 --yes",
)
climate_app = typer.Typer(
    cls=_OneSuggestion, no_args_is_help=True, epilog="Example: co tesla climate on --temp 21 --yes",
    help="Turn the car's climate on, at --temp degrees Celsius if you give it, or off. Changes the car only with --yes.")
charge_app = typer.Typer(
    cls=_OneSuggestion, no_args_is_help=True, epilog="Example: co tesla charge limit 80 --yes",
    help="Start or stop charging, or set how full the battery may get. Changes the car only with --yes.")
tesla_app.add_typer(climate_app, name="climate")
tesla_app.add_typer(charge_app, name="charge")

VIN = typer.Option(None, "--vin", help="Which car, when the account has several; TESLA_VIN by default")
YES = typer.Option(False, "--yes", help="Do it; otherwise preview")


# -- Settings and sign-in -------------------------------------------------------------

def _saved(name: str) -> Optional[str]:
    from ....environment import load_environment, setting

    load_environment()
    return setting(name)


def _region() -> tuple:
    region = (_saved("TESLA_REGION") or "na").lower()
    if region not in REGIONS:
        raise ExperimentError("TESLA_REGION is na (North America, Asia, Australia), eu (Europe, Middle East, Africa) "
                              "or cn (China). Next: co env set TESLA_REGION na")
    return REGIONS[region]


def _domain() -> str:
    domain = key("TESLA_DOMAIN").lower()
    if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", domain):
        raise ExperimentError("TESLA_DOMAIN is a bare domain such as example.com, without https:// or a path. "
                              "Next: co env set TESLA_DOMAIN example.com")
    return domain


def _cache() -> str:
    return cache_name("tesla", key("TESLA_CLIENT_ID") + _region()[0])


def _keep(answer: dict) -> dict:
    """Save the sign-in's next refresh token. Tesla accepts each one once, so losing it means signing in again."""
    from ....environment import global_config_dir
    from ....secret_store import put

    if not answer.get("refresh_token"):
        raise ExperimentError("Tesla returned no renewable sign-in. Next: co tesla connect, and use the link it prints")
    put(global_config_dir(), "TESLA_REFRESH_TOKEN", answer["refresh_token"])
    return answer


def _renew() -> dict:
    refresh = _saved("TESLA_REFRESH_TOKEN")
    if not refresh:
        raise ExperimentError("Tesla is not connected. Next: co tesla connect")
    try:
        answer = request(_region()[2], method="POST", form={
            "grant_type": "refresh_token", "client_id": key("TESLA_CLIENT_ID"), "refresh_token": refresh})
    except ExperimentError as error:
        if error.status in (400, 401):  # no status on this one: another try with the same token cannot work
            raise ExperimentError("The Tesla sign-in has ended: it lasts three months unused, and a new password "
                                  "ends it too. Next: co tesla connect") from None
        raise
    return _keep(answer)


def _advice(status: int, said: str) -> Optional[str]:
    if "mobile_access_disabled" in said:
        return "The car has remote access off. Turn on Allow Mobile Access in the car, under Controls > Safety."
    return {
        401: "Someone may have taken this app's access away. Next: co tesla connect",
        402: "Tesla wants a payment method, or a higher billing limit, on your app at developer.tesla.com.",
        403: "The sign-in may lack this permission. Next: co tesla connect, and leave every box ticked",
        404: "This account has no such car. Check TESLA_VIN or --vin. Next: co env get TESLA_VIN",
        408: "The car is asleep or has no signal. Next: co tesla wake --yes",
        412: "Your Tesla app is not registered in this region yet. Next: co tesla register --yes",
        421: "This account belongs to another region: na, eu or cn. Next: co env set TESLA_REGION eu",
    }.get(status)


def _call(path: str, method: str = "GET"):
    """One Fleet API request, answered with what is inside Tesla's "response"."""
    try:
        return with_cached_token(
            _cache(), _renew, lambda token: request(f"{_region()[0]}/api/1/{path}", token=token, method=method),
            retry=True)["response"]
    except ExperimentError as error:
        advice = _advice(error.status, str(error))
        if not advice:
            raise
        raise ExperimentError(f"{str(error).splitlines()[0]}\n{advice}", status=error.status) from None


# -- Reading the car ------------------------------------------------------------------

def _vin(given: Optional[str]) -> str:
    """The car named here, in TESLA_VIN, or the only one on the account."""
    vin = given or _saved("TESLA_VIN")
    if vin:
        if not re.fullmatch(r"[A-Za-z0-9]{17}", vin):
            raise ExperimentError(f"{vin} is not a VIN, which has 17 letters and digits. Next: co env set TESLA_VIN <vin>")
        return vin.upper()
    cars = _call("vehicles")
    if len(cars) == 1:
        return cars[0]["vin"]
    if not cars:
        raise ExperimentError("This Tesla account has no car. Next: co tesla connect, with the owner's account")
    names = ", ".join(f"{car['vin']} ({car.get('display_name') or 'no name'})" for car in cars)
    raise ExperimentError(f"This account has {len(cars)} cars: {names}. Next: co env set TESLA_VIN <vin>")


def _blocks(vin: str, state: str) -> tuple:
    """(the car's data, where it came from). Neither request wakes the car."""
    if state == "online":
        try:
            return _call(f"vehicles/{segment(vin)}/vehicle_data"), "live"
        except ExperimentError as error:
            if error.status != 408:  # it fell asleep, or lost its signal, just now
                raise
    try:
        return _call(f"vehicles/{segment(vin)}/vehicle_data_cached"), "saved"
    except ExperimentError as error:
        if error.status in (404, 412):  # nothing saved for this car, or a car that saves nothing
            return {}, "none"
        raise


def _summary(data: dict) -> dict:
    """The few fields a person asks about. A field the car did not send is null, never a guess."""
    charge, climate, body = (data.get(name) or {} for name in ("charge_state", "climate_state", "vehicle_state"))

    def age(block):
        return round(time.time() - block["timestamp"] / 1000) if block.get("timestamp") else None

    miles = charge.get("battery_range")
    return {
        "battery": {"percent": charge.get("battery_level"),
                    "range_km": None if miles is None else round(miles * 1.609344),
                    "charging": charge.get("charging_state"), "limit_percent": charge.get("charge_limit_soc"),
                    "minutes_to_full": charge.get("minutes_to_full_charge"), "seconds_old": age(charge)},
        "climate": {"on": climate.get("is_climate_on"), "set_c": climate.get("driver_temp_setting"),
                    "inside_c": climate.get("inside_temp"), "outside_c": climate.get("outside_temp"),
                    "seconds_old": age(climate)},
        "doors": {"locked": body.get("locked"),
                  "open": [name for part, name in OPENINGS.items() if body.get(part)] if "df" in body else None,
                  "seconds_old": age(body)},
    }


@tesla_app.command("status", epilog="Example: co tesla status")
def status(vin: Optional[str] = VIN):
    """Read battery, range, charging, climate, lock and open doors, with how old each part is. Never wakes the car: when it sleeps, prints what it last reported. Read-only."""
    vin = _vin(vin)
    car = _call(f"vehicles/{segment(vin)}")
    data, source = _blocks(vin, car.get("state"))
    emit({"vin": vin, "name": car.get("display_name"), "state": car.get("state"), "data": source, **_summary(data)})
    if source == "saved":
        typer.echo("The car is not awake, so this is what it last reported; seconds_old says when. "
                   "For fresh data, next: co tesla wake --yes", err=True)
    elif source == "none":
        typer.echo("The car is not awake and Tesla has nothing saved for it. Next: co tesla wake --yes", err=True)


@tesla_app.command("wake", epilog="Example: co tesla wake --yes")
def wake(vin: Optional[str] = VIN, yes: bool = YES):
    """Wake a sleeping car, so that it answers and takes commands. Changes the car only with --yes, then waits up to a minute; otherwise previews. It goes back to sleep by itself."""
    note = "Waking uses a little of the car's battery, and Tesla bills about 2 US cents."
    if not mutation(yes, "Wake the car", {"vin": vin or "TESLA_VIN, or your only car"}, note=note):
        return
    vin = _vin(vin)
    begun = time.monotonic()
    car = _call(f"vehicles/{segment(vin)}/wake_up", method="POST")
    while car.get("state") != "online":
        if time.monotonic() - begun > 60:
            raise ExperimentError("The car is still not awake after a minute. It may have no signal, as in an "
                                  "underground garage. Next: co tesla status")
        time.sleep(5)
        car = _call(f"vehicles/{segment(vin)}")
    emit({"vin": vin, "state": "online", "seconds": round(time.monotonic() - begun)})


# -- Commands -------------------------------------------------------------------------

def _program() -> str:
    program = shutil.which("tesla-control")
    if program:
        return program
    if sys.platform == "win32":
        raise ExperimentError("Tesla's tesla-control does not run on Windows. co tesla status works here; for "
                              "commands use macOS, Linux or WSL.")
    raise ExperimentError("Commands need Tesla's tesla-control program, which is not on this computer. With Go "
                          "installed, next: git clone https://github.com/teslamotors/vehicle-command && cd "
                          "vehicle-command && go install ./cmd/tesla-control")


def _control(vin: str, words: list) -> None:
    """Run one signed command, and say what to do when Tesla or the car refuses it."""
    program, key_file = _program(), Path(key("TESLA_KEY_FILE")).expanduser()
    if not key_file.is_file():
        raise ExperimentError(f"TESLA_KEY_FILE names {key_file}, which is not there. It is the private key whose "
                              "public half is on your domain. Next: co env set TESLA_KEY_FILE <path>")

    def run(token):
        with tempfile.TemporaryDirectory() as folder:  # only this user can open it
            token_file = Path(folder) / "token"
            token_file.write_text(token, encoding="utf-8")
            return subprocess.run(
                [program, "-vin", vin, "-key-file", str(key_file), "-token-file", str(token_file),
                 "-connect-timeout", "30s", "-command-timeout", "15s", *words],
                stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace", timeout=90)

    try:
        done = with_cached_token(_cache(), _renew, run, retry=False)
    except subprocess.TimeoutExpired:
        raise ExperimentError("tesla-control did not finish in 90 seconds, so the command may have worked. "
                              "Next: co tesla status") from None
    if done.returncode:
        raise ExperimentError(_refusal(" ".join(done.stderr.split())[-300:]), status=done.returncode)


def _refusal(said: str) -> str:
    if "offline or asleep" in said:
        return "The car is asleep or has no signal, so nothing was sent. Next: co tesla wake --yes"
    if "not been paired with the vehicle" in said:
        return ("The car does not know your key yet. On the phone with the Tesla app, open "
                f"https://tesla.com/_ak/{_domain()} and approve it. Next: run the same command again")
    if "does not support protocol" in said:
        return ("This car does not take signed commands, as with a Model S or X from before 2021. co tesla status "
                "still reads it.")
    if "Unauthorized" in said or "mobile_access_disabled" in said:
        forget_token(_cache())  # the next command asks for a new one
        return f"Tesla refused the sign-in: {said}. Next: co tesla status"
    if "Couldn't verify success" in said:
        return f"The command may have worked: tesla-control said {said}. Next: co tesla status"
    return f"tesla-control said: {said or 'nothing'}. Next: co tesla status"


def _act(vin: Optional[str], yes: bool, operation: str, note: str, commands: list, reached) -> None:
    """Preview, or run the commands and read the car back until reached(charge, climate, body) is true."""
    if not mutation(yes, operation, {"vin": vin or "TESLA_VIN, or your only car", "commands": commands}, note=note):
        return
    vin, refused = _vin(vin), None
    for command in commands:
        try:
            _control(vin, command.split())
        except ExperimentError as error:
            if "could not execute command" not in str(error):
                raise
            refused = error  # a car that is already so refuses too; reading it back tells which
    data, confirmed = {}, False
    for pause in (1,) if refused else (2, 4, 6):
        time.sleep(pause)
        try:
            data = _call(f"vehicles/{segment(vin)}/vehicle_data")
        except ExperimentError as error:
            if refused:
                raise refused from None
            typer.echo(f"The car took the command, but could not be read back. {error}", err=True)
            break
        confirmed = bool(reached(*(data.get(name) or {} for name in
                                   ("charge_state", "climate_state", "vehicle_state"))))
        if confirmed:
            break
    if refused and not confirmed:
        raise refused
    emit({"vin": vin, "confirmed": confirmed, **_summary(data)})
    if data and not confirmed:
        typer.echo("The car took the command and does not show it yet. Next: co tesla status", err=True)


@climate_app.command("on", epilog="Example: co tesla climate on --temp 21 --yes")
def climate_on(
    temp: Optional[float] = typer.Option(None, min=15, max=28, help="Degrees Celsius; the car's last setting by default"),
    vin: Optional[str] = VIN,
    yes: bool = YES,
):
    """Warm up or cool the car. Changes the car only with --yes, then reads it back; otherwise previews. Undo with co tesla climate off."""
    set_temp = [] if temp is None else [f"climate-set-temp {temp}C"]
    _act(vin, yes, "Turn the climate on", "This uses the car's battery until it is turned off. Check who is in it.",
         [*set_temp, "climate-on"],
         lambda charge, climate, body: climate.get("is_climate_on") and (
             temp is None or abs(climate.get("driver_temp_setting", 0) - temp) < 0.5))


@climate_app.command("off", epilog="Example: co tesla climate off --yes")
def climate_off(vin: Optional[str] = VIN, yes: bool = YES):
    """Turn the car's climate off. Changes the car only with --yes, then reads it back; otherwise previews. Undo with co tesla climate on."""
    _act(vin, yes, "Turn the climate off", "A person, a child or a pet may be in the car, relying on it.",
         ["climate-off"], lambda charge, climate, body: climate.get("is_climate_on") is False)


@charge_app.command("limit", epilog="Example: co tesla charge limit 80 --yes")
def charge_limit(
    percent: int = typer.Argument(..., min=50, max=100, help="Stop charging at this percent"),
    vin: Optional[str] = VIN,
    yes: bool = YES,
):
    """Set how full the battery may get. Changes the car only with --yes, then reads it back; otherwise previews. Undo by setting the old limit, which co tesla status shows."""
    _act(vin, yes, "Set the charge limit", "It stays until someone changes it. A low limit can leave too little for a trip.",
         [f"charging-set-limit {percent}"], lambda charge, climate, body: charge.get("charge_limit_soc") == percent)


@charge_app.command("start", epilog="Example: co tesla charge start --yes")
def charge_start(vin: Optional[str] = VIN, yes: bool = YES):
    """Start charging a car that is plugged in. Starts only with --yes, then reads it back; otherwise previews. Undo with co tesla charge stop."""
    _act(vin, yes, "Start charging", "The charger's owner may bill for the power.", ["charging-start"],
         lambda charge, climate, body: charge.get("charging_state") in ("Starting", "Charging"))


@charge_app.command("stop", epilog="Example: co tesla charge stop --yes")
def charge_stop(vin: Optional[str] = VIN, yes: bool = YES):
    """Stop charging. Stops only with --yes, then reads it back; otherwise previews. Undo with co tesla charge start."""
    _act(vin, yes, "Stop charging", "The car stays plugged in and will not fill up by itself.", ["charging-stop"],
         lambda charge, climate, body: charge.get("charging_state") not in (None, "Starting", "Charging"))


@tesla_app.command("lock", epilog="Example: co tesla lock --yes")
def lock(vin: Optional[str] = VIN, yes: bool = YES):
    """Lock the car. Changes the car only with --yes, then reads it back; otherwise previews. Nothing here unlocks it: use the Tesla app, a key card or the phone key."""
    _act(vin, yes, "Lock the car", "Nothing here can unlock it again. A door that is open stays open.", ["lock"],
         lambda charge, climate, body: body.get("locked") is True)


# -- Setting it up --------------------------------------------------------------------

@tesla_app.command("register", epilog="Example: co tesla register --yes")
def register(yes: bool = YES):
    """Register your domain and its public key with Tesla, once per region. Sends them only with --yes; otherwise previews. Run it again after changing the key."""
    domain = _domain()
    page = f"https://{domain}/.well-known/appspecific/com.tesla.3p.public-key.pem"
    if not mutation(yes, "Register your Tesla app", {"domain": domain, "public_key": page},
                    note="Tesla reads the public key from that address, so it must open in a browser first."):
        return
    api, _, tokens = _region()
    partner = request(tokens, method="POST", form={
        "grant_type": "client_credentials", "client_id": key("TESLA_CLIENT_ID"),
        "client_secret": key("TESLA_CLIENT_SECRET"), "audience": api,
        "scope": "openid vehicle_device_data vehicle_cmds vehicle_charging_cmds"})
    emit(request(f"{api}/api/1/partner_accounts", token=partner["access_token"], method="POST",
                 body={"domain": domain}))
    typer.echo("Registered. Next: co tesla connect", err=True)


@tesla_app.command("connect", epilog="Example: co tesla connect  |  co tesla connect '<address>'")
def connect(address: Optional[str] = typer.Argument(
        None, help="The whole address your browser shows after you approve; omit to get the link")):
    """Writes a sign-in that renews itself to the encrypted store. Without an address, only prints the approval link."""
    api, sign_in, tokens = _region()
    client, back = key("TESLA_CLIENT_ID"), f"https://{_domain()}/"
    if not address:
        query = urlencode({"response_type": "code", "client_id": client, "redirect_uri": back, "scope": SCOPES,
                           "state": secrets.token_urlsafe(16), "prompt_missing_scopes": "true"})
        print(f"Your Tesla app must list {back} as an allowed redirect URI. Open this, approve, and copy the whole "
              f"address of the page you land on, even if the page is empty:\n{sign_in}?{query}\n"
              "Next: co tesla connect '<address>'")
        return
    code = parse_qs(urlparse(address).query).get("code", [""])[0]
    if not code:
        raise ExperimentError("That address has no code in it. Copy it after approving, with everything behind the "
                              "question mark, and keep the quotes. Next: co tesla connect")
    _keep(request(tokens, method="POST", form={
        "grant_type": "authorization_code", "client_id": client, "client_secret": key("TESLA_CLIENT_SECRET"),
        "code": code, "audience": api, "redirect_uri": back}))
    forget_token(_cache())  # a token of the account that was connected before
    print(f"Tesla connected; it renews itself from now on. For commands, open https://tesla.com/_ak/{_domain()} on the "
          "phone with the Tesla app and approve the key.\nNext: co tesla status")
