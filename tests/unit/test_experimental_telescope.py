"""`co telescope` (#4281), offline: a pretend sky, telescope and camera. The places come from astropy 8 and NASA's Horizons."""

import json
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import pytest
import requests
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, sky, telescope
from connectonion.cli.main import app

pytest.importorskip("alpaca")
from alpaca import camera, discovery, exceptions, management  # noqa: E402
from alpaca import telescope as mounts  # noqa: E402

runner = CliRunner()
EVENING = datetime(2026, 12, 26, 23, 0, tzinfo=timezone.utc).timestamp()
MORNING = datetime(2026, 12, 26, 5, 20, tzinfo=timezone.utc).timestamp()
NOON = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc).timestamp()
SUSSEX = (51.07861, -0.29444)
M42 = ["--ra", "83.82", "--dec", "-5.39"]


class Mount:
    """A telescope that arrives after `steps` looks."""

    def __init__(self, *address):
        self.steps, self.log = 2, []
        self.Connected, self.AtPark, self.Tracking, self.EquatorialSystem = False, True, False, 1
        self.Name, (self.SiteLatitude, self.SiteLongitude) = "Pretend Telescope", SUSSEX
        self.RightAscension, self.Declination, self.goal = 0.0, 0.0, None
        self.hours_off = 0

    @property
    def SiderealTime(self):
        return (sky.sidereal(self.SiteLongitude, telescope.time.time()) / 15 + self.hours_off) % 24

    @property
    def Slewing(self):
        self.steps -= 1
        if self.steps <= 0 and self.goal:
            self.RightAscension, self.Declination = self.goal
            self.goal = None
        return self.goal is not None

    def Unpark(self):
        self.AtPark = False

    def SlewToCoordinatesAsync(self, ra, dec):
        assert not self.AtPark and self.Tracking
        self.log.append((ra, dec))
        self.goal = (ra, dec)

    def AbortSlew(self):
        if self.AtPark:
            raise exceptions.ParkedException("parked")
        self.log.append("abort")
        self.goal = None

    def Park(self):
        self.log.append("park")
        self.AtPark, self.Tracking = True, False


class Camera:
    Connected, Name, ImageReady = True, "Pretend Camera", True
    ImageArray = [[1, 2], [3, 4], [5, 70000]]  # three columns of two: Alpaca counts down the columns
    ImageArrayInfo = SimpleNamespace(Rank=2, ImageElementType=2)

    def __init__(self, *address):
        pass

    def StartExposure(self, seconds, light):
        assert light


@pytest.fixture
def night(monkeypatch):
    night = SimpleNamespace(mount=Mount(), now=EVENING, settings={}, devices=[
        {"DeviceName": "Pretend Telescope", "DeviceType": "Telescope", "DeviceNumber": 0},
        {"DeviceName": "Pretend Camera", "DeviceType": "Camera", "DeviceNumber": 0}])
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: night.settings.get(name))
    monkeypatch.setattr(discovery, "search_ipv4", lambda **kwargs: ["192.168.1.20:32323"])
    monkeypatch.setattr(management, "configureddevices", lambda server: night.devices)
    monkeypatch.setattr(mounts, "Telescope", lambda *address: night.mount)
    monkeypatch.setattr(camera, "Camera", Camera)
    monkeypatch.setattr(telescope, "time", SimpleNamespace(time=lambda: night.now, monotonic=lambda: 0, sleep=lambda _: None))
    return night


def co(*args):
    result = runner.invoke(app, ["telescope", *map(str, args)])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["telescope", *map(str, args)]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_the_catalogue_place_is_a_third_of_a_degree_off_today():
    today = sky.precess(83.82, -5.39, EVENING)
    assert today == pytest.approx((84.1517, -5.3743), abs=0.001)
    assert sky.precess(*today, EVENING, back=True) == pytest.approx((83.82, -5.39), abs=1e-6)


def test_a_place_across_the_start_of_the_grid_stays_between_0_and_360():
    assert sky.precess(359.9, 10, EVENING)[0] == pytest.approx(0.2458, abs=0.001)


def test_the_sun_stands_low_in_the_south_at_noon_in_december():
    up, around = sky.height(*sky.sun(NOON), *SUSSEX, NOON)
    assert up == pytest.approx(15.5, abs=0.2)
    assert around == pytest.approx(180, abs=2)


def test_find_says_where_it_is_and_when_it_is_next_up_in_the_dark(night):
    night.now = MORNING
    answer = co("find", *M42)
    assert answer["altitude"] == pytest.approx(-4.4, abs=0.3)
    window = {name: datetime.fromisoformat(at).astimezone(timezone.utc) for name, at in answer["next_dark_and_up"].items()
              if name != "highest_altitude"}
    assert (window["from"].day, window["from"].hour) == (26, 18)
    assert (window["to"].day, window["to"].hour) == (27, 3)
    assert answer["next_dark_and_up"]["highest_altitude"] == pytest.approx(33.5, abs=0.3)


def test_find_works_without_a_telescope_when_the_place_is_given(night):
    night.devices = []
    assert co("find", "--ra", 0, "--dec", -80, "--lat", 60, "--lon", 0)["next_dark_and_up"] is None
    assert "ALPACA_URL" in failure("find", *M42)


def test_goto_without_yes_shows_the_target_and_moves_nothing(night):
    preview = co("goto", *M42)
    assert preview["target"]["telescope"] == "Pretend Telescope"
    assert preview["body"]["altitude"] > 30
    assert "co telescope stop" in preview["note"] and "Sun is up" not in preview["note"]
    assert night.mount.log == [] and night.mount.AtPark


def test_goto_unparks_points_in_todays_grid_and_follows(night):
    assert co("goto", *M42, "--yes")["off_by_degrees"] == 0
    assert night.mount.log == [pytest.approx((84.1517 / 15, -5.3743), abs=0.001)]
    assert night.mount.Tracking


def test_a_telescope_that_counts_in_j2000_gets_j2000(night):
    night.mount.EquatorialSystem = 2
    co("goto", *M42, "--yes")
    assert night.mount.log == [pytest.approx((83.82 / 15, -5.39), abs=1e-4)]


@pytest.mark.parametrize("when", [MORNING, NOON, EVENING])
def test_the_sun_is_refused_at_any_hour(night, when):
    night.now = when
    assert "blind a person" in failure("goto", "Sun", "--yes")
    assert night.mount.log == []


def test_the_sun_limit_is_twenty_degrees(night):
    night.now = NOON
    across, up = sky.precess(*sky.sun(NOON), NOON, back=True)
    assert "Refused" in failure("goto", "--ra", across, "--dec", up + 19.8, "--yes")
    preview = co("goto", "--ra", across, "--dec", up + 20.2)
    assert "The Sun is up" in preview["note"]
    assert night.mount.log == []


@pytest.mark.parametrize("hours", [-6, 11, 0.5])
def test_a_telescope_with_a_wrong_clock_is_not_moved(night, hours):
    night.mount.hours_off = hours
    assert "clocks" in failure("goto", *M42, "--yes")
    assert night.mount.log == []


def test_a_clock_that_is_some_minutes_off_is_fine(night):
    night.mount.hours_off = -0.2
    assert co("goto", *M42, "--yes")["off_by_degrees"] == 0


def test_an_https_address_is_refused_because_the_library_would_use_plain_http(night):
    night.settings["ALPACA_URL"] = "https://scope.example.com"
    assert "http:// address in your own network" in failure("devices")


def test_a_target_below_the_horizon_is_refused_with_the_time_it_is_up(night):
    night.now = MORNING
    said = failure("goto", *M42, "--yes")
    assert "too low" in said and "up in the dark from 2026-12-2" in said
    assert night.mount.log == []


def test_a_goto_that_was_stopped_halfway_is_not_a_success(night):
    night.mount.SlewToCoordinatesAsync = lambda ra, dec: None
    assert "stopped" in failure("goto", *M42, "--yes")


def test_ctrl_c_during_a_move_stops_the_telescope(night, monkeypatch):
    def interrupt(_):
        raise KeyboardInterrupt

    night.mount.steps = 9
    monkeypatch.setattr(telescope.time, "sleep", interrupt)
    runner.invoke(app, ["telescope", "goto", *M42, "--yes"])
    assert night.mount.log[-1] == "abort"


def test_stop_ends_the_move_and_the_following(night):
    night.mount.AtPark, night.mount.Tracking = False, True
    assert co("stop") == {"stopped": True, "parked": False}
    assert night.mount.log == ["abort"] and not night.mount.Tracking


def test_stop_on_a_parked_telescope_is_no_error(night):
    assert co("stop") == {"stopped": True, "parked": True}


def test_park_waits_until_it_is_parked(night):
    night.mount.AtPark = False
    assert co("park") == {"parked": True}


def test_a_photo_is_a_fits_file_with_its_rows_the_right_way_round(night, tmp_path):
    file = tmp_path / "m42.fits"
    answer = co("photo", "--seconds", 10, "--output", file)
    assert (answer["width"], answer["height"], answer["brightest"]) == (3, 2, 70000)
    content = file.read_bytes()
    assert len(content) == 2 * 2880
    cards = [content[at:at + 80].decode() for at in range(0, 2880, 80)]
    assert cards[0] == "SIMPLE  =                    T".ljust(80)
    assert "NAXIS1  =                    3".ljust(80) in cards and "END".ljust(80) in cards
    numbers = [int.from_bytes(content[2880 + at:2884 + at], "big") for at in range(0, 24, 4)]
    assert numbers == [1, 3, 5, 2, 4, 70000]


def test_a_photo_never_replaces_a_file(night, tmp_path):
    file = tmp_path / "m42.fits"
    file.write_text("mine")
    assert "new .fits file" in failure("photo", "--output", file)
    assert "new .fits file" in failure("photo", "--output", tmp_path / "m42.jpg")
    assert file.read_text() == "mine"


def test_two_telescopes_need_words_from_one_name(night):
    night.devices.append({"DeviceName": "Garden", "DeviceType": "Telescope", "DeviceNumber": 1})
    assert "Pretend Telescope; Garden" in failure("stop")
    assert co("stop", "--device", "garden")["stopped"]


def test_a_telescope_that_went_away_is_explained(night, monkeypatch):
    def gone(server):
        raise requests.ConnectionError

    monkeypatch.setattr(management, "configureddevices", gone)
    assert "does not answer" in failure("park")


def test_the_devices_own_reason_reaches_the_reader(night):
    def refuse():
        raise exceptions.DriverException(0x500, "Cable wrap limit")

    night.mount.Park = refuse
    assert "Cable wrap limit" in failure("park")


def test_a_planet_comes_from_horizons_in_todays_grid(night, monkeypatch):
    asked = {}
    row = " 2026-Dec-26 00:00:00.000, ,m,   149.29014,    13.44735,\n"
    monkeypatch.setattr(sky, "request", lambda url, params: asked.update(params) or {"result": f"x\n$$SOE\n{row}$$EOE\n"})
    assert sky.target("Jupiter", None, None, SUSSEX, EVENING) == ("Jupiter", (149.29014, 13.44735))
    assert asked["COMMAND"] == "'599'" and asked["SITE_COORD"] == "'-0.3,51.1,0'"


def test_a_name_is_looked_up_at_the_second_address_when_the_first_fails(monkeypatch):
    def answer(url, raw):
        if "cds.unistra" in url:
            raise api.ExperimentError("moved", status=302)
        return "" if "Nowhere" in url else "#=S=Simbad\n%C.0 *\n%J 0.39988458 +72.23661528 (8) = 00 01 35.972 +72 14 11.82\n"

    monkeypatch.setattr(sky, "request", answer)
    name, place = sky.target("HIP 123", None, None, SUSSEX, EVENING)
    assert place == pytest.approx(sky.precess(0.39988458, 72.23661528, EVENING))
    with pytest.raises(api.ExperimentError, match="no position for Nowhere"):
        sky.target("Nowhere", None, None, SUSSEX, EVENING)


def test_half_a_place_is_refused(night):
    assert "both --ra and --dec" in failure("find", "--ra", 83.82, "--lat", 0, "--lon", 0)


def test_a_name_reaches_the_catalogue_that_takes_it_after_the_question_mark(monkeypatch):
    asked = []
    answer = SimpleNamespace(is_success=True, text="%J 279.2347 +38.7837")

    def send(method, url, **sent):
        asked.append(str(httpx.Request(method, url, params=sent["params"]).url))
        return answer

    monkeypatch.setattr(httpx, "request", send)
    assert sky._catalogue("Vega") == (279.2347, 38.7837)
    assert asked[0].endswith("?Vega")


def test_reports_round_the_site_without_changing_sky_calculations(night, monkeypatch):
    places = []
    calculate = telescope.sky

    def observed(spot, place, now):
        places.append(place)
        return calculate(spot, place, now)

    monkeypatch.setattr(telescope, "sky", observed)
    assert co("find", *M42)["seen_from"] == {"lat": 51.08, "lon": -0.29}
    assert co("goto", *M42)["body"]["seen_from"] == [51.08, -0.29]
    assert places == [SUSSEX, SUSSEX]
    assert night.mount.log == []
