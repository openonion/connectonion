"""`co plug` (#4387), offline: what Shelly and Tasmota plugs answer, and what is done when they answer something else."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
SHELLY, TASMOTA = "192.168.1.41", "192.168.1.42"


@pytest.fixture
def home(monkeypatch, tmp_path):
    """A Shelly with a heater and a Tasmota with a lamp. home.asked lists every request as (host, path, params)."""
    home = SimpleNamespace(on={SHELLY: True, TASMOTA: True}, mac={SHELLY: "A8032AB636EC", TASMOTA: "2C:3A:E8:01:02:03"},
                           gen=2, outlets=1, meter=True, stuck=False, down=set(), password=None, asked=[])

    def shelly(path, params):
        if path == "/shelly":
            return {"gen": home.gen} if home.gen > 1 else {"type": "SHPLG-S"}
        if path == "/rpc/Switch.Set":
            home.on[SHELLY] = home.on[SHELLY] if home.stuck else params["on"] == "true"
            return {"was_on": True}
        switch = {"output": home.on[SHELLY], **({"apower": 1180.0, "aenergy": {"total": 11679.0}} if home.meter else {})}
        return {"sys": {"mac": home.mac[SHELLY]}, **{f"switch:{number}": switch for number in range(home.outlets)}}

    def tasmota(path, params):
        if path != "/cm":
            return None
        if params["cmnd"].startswith("Power "):
            home.on[TASMOTA] = params["cmnd"] == "Power on"
            return {"POWER": "AN" if home.on[TASMOTA] else "AUS"}
        return {"Status": {"Power": str(int(home.on[TASMOTA]))}, "StatusNET": {"Mac": home.mac[TASMOTA]},
                "StatusSTS": {"POWER": "AN" if home.on[TASMOTA] else "AUS"},
                "StatusSNS": {"ENERGY": {"Total": 3.185, "Yesterday": 3.058, "Today": 0.127, "Power": 9}}}

    def answer(method, url, params=None, auth=None, **_kwargs):
        url = httpx.URL(url)
        home.asked.append((url.host, url.path, params))
        if url.host in home.down:
            raise httpx.ConnectTimeout("too slow")
        given = params.get("password") if url.host == TASMOTA else auth and auth._password.decode()
        if home.password and url.path != "/shelly" and given != home.password:
            return httpx.Response(401, json={}, request=httpx.Request(method, url))
        if url.host not in home.on:
            return httpx.Response(200, text="<html>a printer</html>", request=httpx.Request(method, url))
        said = (shelly if url.host == SHELLY else tasmota)(url.path, params)
        return httpx.Response(404 if said is None else 200, json=said, request=httpx.Request(method, url))

    monkeypatch.setattr(api.httpx, "request", answer)
    monkeypatch.setattr(environment, "global_config_dir", lambda: tmp_path)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: home.password_saved if name == "PLUG_PASSWORD" else None)
    home.password_saved = None
    return home


def co(*words):
    return runner.invoke(app, ["plug", *words])


def data(*words):
    result = co(*words)
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout.splitlines()[0])


def problem(*words):
    result = co(*words)
    assert isinstance(result.exception, api.ExperimentError), result.output
    return str(result.exception)


@pytest.fixture
def named(home):
    data("name", "heater", SHELLY, "--heats")
    data("name", "lamp", TASMOTA)
    home.asked.clear()
    return home


def orders(home):
    return [one for one in home.asked if one[1].endswith("Switch.Set") or (one[2] or {}).get("cmnd", "").startswith("Power ")]


def test_naming_a_plug_finds_out_which_kind_it_is(home):
    assert data("name", "heater", SHELLY)["kind"] == "shelly"
    assert data("name", "lamp", TASMOTA)["kind"] == "tasmota"


def test_the_biggest_user_comes_first(named):
    assert [(line["plug"], line["watts"]) for line in data("list")] == [("heater", 1180.0), ("lamp", 9)]


def test_switching_waits_for_yes_and_the_preview_shows_what_it_draws(named):
    preview = data("off", "heater")
    assert preview["target"]["watts_now"] == 1180.0 and "loses power at once" in preview["note"]
    assert orders(named) == []


@pytest.mark.parametrize("name, address", [("heater", SHELLY), ("lamp", TASMOTA)])
def test_the_new_state_is_read_back_from_the_plug(named, name, address):
    assert data("off", name, "--yes") == {"plug": name, "on": False, "was_on": True}
    assert named.on[address] is False
    assert data("on", name, "--yes")["on"] is True


def test_only_a_plug_that_heats_says_heat_in_the_preview(named):
    assert "HEAT" in data("on", "heater")["note"]
    assert "HEAT" not in data("on", "lamp")["note"]


def test_a_plug_that_stays_on_is_an_error_not_done(named):
    named.stuck = True
    assert "still on" in problem("off", "heater", "--yes")


def test_another_plug_at_the_old_address_is_never_switched(named):
    named.mac[SHELLY] = "FFFFFFFFFFFF"
    assert "is not heater" in problem("off", "heater", "--yes")
    assert orders(named) == []


def test_a_plug_that_is_offline_says_so(named):
    named.down.add(SHELLY)
    assert "No answer from the plug" in problem("off", "heater", "--yes")
    lines = data("list")
    assert [line["plug"] for line in lines] == ["lamp", "heater"] and "No answer" in lines[1]["problem"]


def test_renamed_state_words_do_not_hide_that_a_lamp_is_on(named):
    assert data("list")[1]["on"] is True  # this Tasmota says AN


def test_usage_is_in_kwh(named):
    assert data("usage", "heater")["kwh_total"] == 11.679
    assert data("usage", "lamp")["kwh_today"] == 0.127


def test_a_plug_without_a_meter_can_be_switched_and_has_no_usage(named):
    named.meter = False
    assert "no meter" in problem("usage", "heater")
    assert data("off", "heater", "--yes")["on"] is False


@pytest.mark.parametrize("name, address", [("heater", SHELLY), ("lamp", TASMOTA)])
def test_a_wrong_password_names_the_setting_and_is_not_printed(home, name, address):
    home.password, home.password_saved = "right-one", "wrong-one"
    said = problem("name", name, address)
    assert "co env set PLUG_PASSWORD" in said and "wrong-one" not in said
    home.password_saved = "right-one"
    assert data("name", name, address)["on"] is True


@pytest.mark.parametrize("address", ["8.8.8.8", "plug.example.com", "192.168.1.4/x", "admin@192.168.1.4"])
def test_only_an_address_at_home_is_asked(home, address):
    assert "home network" in problem("name", "x", address)
    assert home.asked == []


def test_a_device_that_is_no_plug_is_not_saved(home):
    assert "not as a Shelly or Tasmota plug" in problem("name", "x", "192.168.1.99")
    assert data("list") == []


def test_a_strip_and_a_first_generation_shelly_are_sent_to_home_assistant(home):
    home.outlets = 2
    assert "2 outlets" in problem("name", "strip", SHELLY)
    home.gen = 1
    assert "first-generation" in problem("name", "old", SHELLY)
    assert data("list") == []


def test_a_forgotten_name_is_gone_and_the_error_lists_the_others(named):
    data("forget", "heater")
    said = problem("off", "heater", "--yes")
    assert "No plug is called heater" in said and "lamp" in said
    assert named.asked == []
