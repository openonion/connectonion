"""co drone (#4221): the limits of a plan, and a drone that comes down whatever happens. No drone, no radio."""

import contextlib
import json
import queue
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import drone
from connectonion.cli.commands.experiments.api import ExperimentError


class FakeDrone:
    """Follows the plan it was given, and writes down each order. Its clock runs 0.05 s per reading."""

    def __init__(self):
        self.orders, self.now, self.began, self.path = [], 0.0, None, []
        self.battery, self.power, self.unsure, self.climbs, self.breaks_at = 4.1, 0, 0.0001, True, None
        self.locked, self.flying, self.link_uri = False, False, "udp://pretend"
        self.high_level_commander = SimpleNamespace(
            define_trajectory=lambda *a: None, start_trajectory=self._start,
            land=lambda *a: self.orders.append("land"), stop=lambda: self.orders.append("motors off"))
        self.commander = SimpleNamespace(send_notify_setpoint_stop=lambda: self.orders.append("free"))
        self.param = SimpleNamespace(set_value=lambda *a: None)
        self.mem = SimpleNamespace(get_mems=lambda kind: [self])
        self.supervisor = self
        self.is_armed = self.can_fly = True
        self.can_be_armed = self.is_tumbled = self.is_crashed = False

    is_flying = property(lambda self: self.flying)
    is_locked = property(lambda self: self.locked)

    def read_state_list(self):
        return ["Is locked"] if self.locked else ["Can fly"]

    def send_emergency_stop(self):
        self.orders.append("cut")
        self.locked = True

    def write_data_sync(self):
        self.orders.append("plan")
        return True

    def _start(self, *_, **__):
        self.orders.append("start")
        self.began = self.now

    def height(self):
        if self.began is None or not self.climbs:
            return 0.0
        left = self.now - self.began
        for seconds, there in self.path:
            left -= seconds
            if left <= 0:
                return there[2] / 100
        return 0.0

    def get(self, timeout):
        self.now += 0.05
        if self.breaks_at and self.now > self.breaks_at:
            raise queue.Empty
        reading = {"pm.vbat": self.battery, "pm.state": self.power, **dict.fromkeys(drone.UNSURE, self.unsure)}
        return {**reading, **dict(zip(drone.PLACE, (0.0, 0.0, self.height())))}


@pytest.fixture
def fake(monkeypatch, tmp_path):
    one = FakeDrone()
    one.queue = []

    @contextlib.contextmanager
    def link():
        yield one, one

    def sleep(seconds):
        one.now += seconds

    monkeypatch.setattr(drone, "_link", link)
    monkeypatch.setattr(drone, "_files", lambda: tmp_path)
    monkeypatch.setattr(drone, "time", SimpleNamespace(monotonic=lambda: one.now, sleep=sleep))
    monkeypatch.setattr(drone.signal, "signal", lambda *a: None)
    return one


def run(fake, *words):
    if words[0] == "fly":
        with contextlib.suppress(ExperimentError):
            fake.path = drone._plan(words[1])
    return CliRunner().invoke(drone.drone_app, list(words))


def test_a_plan_becomes_a_path_that_ends_on_the_floor():
    path = drone._plan("Up 50, forward  30, left 20, hover 3")
    assert [there for _, there in path] == [(0, 0, 50), (30, 0, 50), (30, 20, 50), (30, 20, 50), (30, 20, 0)]
    assert drone._plan("up 50, land") == drone._plan("up 50")


@pytest.mark.parametrize("plan, says", [
    ("", 'starts with "up"'),
    ("forward 50", 'starts with "up"'),
    ("up 150", "150 cm high"),
    ("up 50, down 40", "10 cm high"),
    ("up 50, forward 100, left 120", "156 cm from the start"),
    ("up 50, land, up 50", '"land" is not a move'),
    ("up 50, flip 1", '"flip 1" is not a move'),
    ("up -50", "is not a move"),
    ("up 50, hover 40, hover 40", "over 60 seconds"),
    ("up 50" + ", hover 1" * 20, "20 moves at most"),
])
def test_a_plan_outside_the_limits_is_refused_before_the_drone_is_reached(fake, plan, says):
    result = run(fake, "fly", plan, "--yes")
    assert says in str(result.exception) and "Next:" in str(result.exception)
    assert fake.now == 0 and fake.orders == []


def test_each_move_starts_and_ends_at_rest_where_the_last_one_ended():
    path = drone._plan("up 80, forward 50, back 100, down 30")
    pieces = drone._pieces(path)
    here = (0, 0, 0)
    for (seconds, *axes), (_, there) in zip(pieces, path):
        for curve, start, end in zip(axes, here, there):
            assert curve[0] == start / 100 and curve[1] == 0
            assert sum(part * seconds**power for power, part in enumerate(curve)) == pytest.approx(end / 100)
            assert sum(power * part * seconds ** (power - 1) for power, part in enumerate(curve) if power) == pytest.approx(0, abs=1e-9)
        here = there


def test_the_stored_plan_goes_on_below_the_floor_so_the_motors_idle_without_this_program():
    seconds, *_, height = drone._pieces(drone._plan("up 50"))[-1]
    assert sum(part * seconds**power for power, part in enumerate(height)) < 0


def test_the_longest_plan_fits_the_memory_of_the_drone():
    from cflib.crazyflie.mem import Poly4D

    pieces = drone._pieces(drone._plan("up 50" + ", hover 1" * 19))
    stored = [Poly4D(seconds, *(Poly4D.Poly(axis) for axis in axes)).pack() for seconds, *axes in pieces]
    assert sum(len(piece) for piece in stored) <= 4096


def test_without_yes_it_checks_the_drone_and_stays_on_the_ground(fake):
    shown = json.loads(run(fake, "fly", "up 50, forward 50").stdout)
    assert shown["body"]["battery_volts"] == 4.1 and shown["body"]["path_cm"][-1]["height"] == 0
    assert "falls" in shown["note"] and fake.orders == []


def test_the_drone_has_the_whole_plan_before_it_takes_off(fake):
    result = run(fake, "fly", "up 50, forward 50", "--yes")
    assert json.loads(result.stdout) == {"landed": True, "early_because": None}
    assert fake.orders == ["plan", "free", "start", "motors off"]


@pytest.mark.parametrize("change, says", [
    ({"battery": 3.5}, "3.50 volts"),
    ({"power": 1}, "on the charger"),
    ({"locked": True, "can_fly": False}, "Is locked"),
    ({"flying": True}, "not ready to take off"),
    ({"unsure": 0.0}, "does not know where it is"),
])
def test_a_drone_that_is_not_fit_stays_on_the_ground(fake, change, says):
    for name, value in change.items():
        setattr(fake, name, value)
    result = run(fake, "fly", "up 50", "--yes")
    assert says in str(result.exception) and "start" not in fake.orders


def test_a_drone_that_drifts_in_its_own_reckoning_stays_on_the_ground(fake, monkeypatch):
    calm = fake.get
    monkeypatch.setattr(fake, "get", lambda timeout: {**calm(timeout), "kalman.varPX": fake.now})
    assert "does not know where it is" in str(run(fake, "fly", "up 50", "--yes").exception)


def during(fake, monkeypatch, act, at=6.0):
    """Do something once the drone has flown for a while."""
    calm, done = fake.get, []

    def get(timeout):
        if fake.began is not None and fake.now > fake.began + at and not done:
            done.append(True)
            act()
        return calm(timeout)

    monkeypatch.setattr(fake, "get", get)


def test_land_from_another_terminal_ends_the_flight_gently(fake, monkeypatch, tmp_path):
    during(fake, monkeypatch, (tmp_path / "land").touch)
    result = run(fake, "fly", "up 50, hover 20", "--yes")
    assert json.loads(result.stdout)["early_because"] == "told to"
    assert fake.orders[-2:] == ["land", "motors off"] and not (tmp_path / "land").exists()


def test_stop_from_another_terminal_cuts_the_motors_at_once(fake, monkeypatch, tmp_path):
    during(fake, monkeypatch, (tmp_path / "stop").touch)
    result = run(fake, "fly", "up 50, hover 20", "--yes")
    assert "cut" in fake.orders and "land" not in fake.orders
    assert "fell" in str(result.exception)


def test_a_stop_given_while_it_gets_ready_still_counts(fake, tmp_path):
    fake.write_data_sync = lambda: (tmp_path / "stop").touch() or True
    run(fake, "fly", "up 50, hover 20", "--yes")
    assert fake.orders[-2:] == ["cut", "motors off"]


def test_ctrl_c_lands_the_drone(fake, monkeypatch):
    def interrupt():
        raise KeyboardInterrupt

    during(fake, monkeypatch, interrupt)
    run(fake, "fly", "up 50, hover 20", "--yes")
    assert fake.orders[-2:] == ["land", "motors off"]


@pytest.mark.parametrize("change, why", [({"climbs": False}, "it did not climb"), ({"power": 3}, "its battery is low")])
def test_a_flight_that_goes_wrong_ends_early_and_says_why(fake, monkeypatch, change, why):
    during(fake, monkeypatch, lambda: [setattr(fake, name, value) for name, value in change.items()], at=0)
    result = run(fake, "fly", "up 50, hover 20", "--yes")
    assert json.loads(result.stdout)["early_because"] == why


def test_a_broken_connection_sends_nothing_more(fake):
    fake.path, fake.breaks_at = drone._plan("up 50, hover 20"), 12
    with pytest.raises(queue.Empty):
        drone._fly(fake, fake, fake.path)
    assert fake.orders[-1] == "start"


def test_stop_reaches_the_drone_itself_when_no_command_is_flying_it(fake):
    assert json.loads(run(fake, "stop").stdout) == {"motors": "off"}
    assert fake.orders == ["cut"]


def test_land_on_the_floor_only_switches_the_motors_off(fake):
    run(fake, "land")
    assert fake.orders == ["motors off"]


def test_looking_at_a_drone_in_the_air_does_not_drop_it(monkeypatch, tmp_path):
    """The library's close_link() sends "no thrust" first, which a Crazyflie obeys in the middle of a flight."""
    import cflib.crazyflie
    import cflib.crtp

    sent = []

    class Listening:
        def __init__(self, rw_cache):
            hook = lambda: SimpleNamespace(add_callback=lambda act: self.told.append(act))
            self.told, self.log = [], SimpleNamespace(add_config=lambda log: None)
            self.connected, self.connection_failed = hook(), hook()
            self.commander = SimpleNamespace(send_setpoint=lambda *a: sent.append(a))

        def open_link(self, uri):
            self.told[0](uri)

        def close_link(self):
            self.commander.send_setpoint(0, 0, 0, 0)
            sent.append("closed")

    monkeypatch.setattr(drone, "_files", lambda: tmp_path)
    monkeypatch.setattr(cflib.crtp, "init_drivers", lambda: None)
    monkeypatch.setattr(cflib.crazyflie, "Crazyflie", Listening)
    monkeypatch.setattr("cflib.crazyflie.log.LogConfig.start", lambda self: None)
    with drone._link():
        pass
    assert sent == ["closed"]
