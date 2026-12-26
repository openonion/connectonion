"""`co android`, `co iphone` and `co watch` (#4216, #4321), offline: what each command asks, and what it says back.

agent-device's answers are copied from 0.22.14 on an Android 15 emulator.
"""

import json
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, phone
from connectonion.cli.main import app

runner = CliRunner()
SCREEN = """Page: com.android.settings
App: com.android.settings
Snapshot: 15 visible nodes (29 total)
Collapsed 14 Android helper nodes from the agent-facing text snapshot; use --raw or --json for the full hierarchy.
@e5 [group] "Search settings"
@e10 [group] "Network & internet, Mobile, Wi-Fi, hotspot"
"""
PHONE = {"platform": "android", "id": "R58N", "name": "Pixel 9", "kind": "device", "osVersion": "16", "booted": True}
SIMULATOR = {**PHONE, "id": "emulator-5554", "name": "phone", "kind": "emulator"}
WATCH = {"identifier": "CORE-1", "deviceProperties": {"name": "Sam's Watch", "osVersionNumber": "27.1"},
         "hardwareProperties": {"platform": "watchOS", "reality": "physical", "udid": "UDID-1", "marketingName": "Watch"}}


HELD = json.dumps({"data": {"sessions": [
    {"name": "co-android-R58N", "device": "Pixel 9", "id": "R58N"},
    {"name": "co-iphone-U1", "device": "iPhone", "id": "U1"},
    {"name": "qa", "device": "Someone else's", "id": "other"}]}})
FREE = json.dumps({"data": {"sessions": []}})


def found(*phones):
    return json.dumps({"data": {"devices": list(phones)}})


def fails(code: str, message: str, hint: str = "Fix the command arguments."):
    return SimpleNamespace(returncode=1, stdout="", stderr=f"Error ({code}): {message} Next: {hint}\nLog: /tmp/x.ndjson\n")


@pytest.fixture
def desk(monkeypatch):
    """A computer whose programs a test can replace: the first word that matches answers."""
    desk = SimpleNamespace(calls=[], missing=set(), answers={"session": HELD})

    def run(command, **kwargs):
        desk.calls.append((command, kwargs))
        for word, answer in desk.answers.items():
            if word in command:
                answer = answer(command) if callable(answer) else answer
                return answer if not isinstance(answer, str) else SimpleNamespace(returncode=0, stdout=answer, stderr="")
        return SimpleNamespace(returncode=0, stdout=SCREEN, stderr="")

    monkeypatch.setattr(phone.shutil, "which", lambda name: None if name in desk.missing else f"/bin/{name}")
    monkeypatch.setattr(phone.subprocess, "run", run)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    # What reached a phone; looking up which phones there are is not that.
    desk.asked = lambda: [command[1:] for command, _ in desk.calls if command[1] not in ("session", "devices")]
    return desk


def failure(*args):
    error = runner.invoke(app, list(args)).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def session():
    return ["--platform", "android", "--session", "co-android-R58N"]


def test_screen_prints_items_with_refs_and_drops_the_tools_own_lines(desk):
    result = runner.invoke(app, ["android", "screen"])
    assert result.stdout.splitlines() == [
        "App: com.android.settings", '@e5 [group] "Search settings"', '@e10 [group] "Network & internet, Mobile, Wi-Fi, hotspot"']
    assert desk.asked() == [["snapshot", "-i", *session()]]


@pytest.mark.parametrize("args", [
    ["open", "com.android.settings"], ["tap", "@e5"], ["type", "hi"], ["swipe", "down"], ["back"], ["home"]])
@pytest.mark.parametrize("name", ["android", "iphone"])
def test_nothing_reaches_the_phone_without_yes(desk, name, args):
    result = runner.invoke(app, [name, *args])
    assert json.loads(result.stdout)["preview"].endswith(f"on {name}")
    assert desk.calls == []


@pytest.mark.parametrize("target, sent", [
    ("@e5", ["@e5"]), ("@e5-s12", ["@e5-s12"]), ("540,1200", ["540", "1200"]),
    ("Network & internet", ['text="Network & internet"']), ('say "hi"', ['text="say \\"hi\\""']), ("设置", ['text="设置"'])])
def test_tap_takes_a_ref_a_point_or_the_words_then_shows_the_new_screen(desk, target, sent):
    result = runner.invoke(app, ["android", "tap", target, "--yes"])
    assert desk.asked() == [["press", *sent, "--settle", *session()], ["snapshot", "-i", *session()]]
    assert "@e5" in result.stdout


def test_a_tap_that_reports_no_change_is_still_followed_by_a_fresh_look(desk):
    # Seen on the emulator: "+0 -0, unchanged" for a tap whose new page came a moment later.
    desk.answers["press"] = 'Tapped text="Search settings" (540, 239)\nsettled after 1266ms: +0 -0 (~33 unchanged)\n'
    result = runner.invoke(app, ["android", "tap", "Search settings", "--yes"])
    assert "unchanged" not in result.stdout and "@e10" in result.stdout


def test_typed_text_goes_in_by_stdin_so_other_programs_cannot_read_it(desk):
    runner.invoke(app, ["android", "type", "拿铁 --yes", "--into", "@e7", "--enter", "--yes"])
    _, (fill, kwargs), (enter, _), _ = desk.calls
    assert fill[1:] == ["fill", "@e7", "--text-stdin", "--settle", *session()] and kwargs["input"] == "拿铁 --yes"
    assert enter[1:] == ["keyboard", "enter", *session()]


def test_type_without_a_field_uses_the_one_in_use(desk):
    runner.invoke(app, ["iphone", "type", "hi", "--yes"])
    assert desk.asked()[0][:2] == ["fill", "focused=true editable=true"]


START = ["--platform", "android", "--session"]


@pytest.mark.parametrize("phones, args, sent", [
    # agent-device by itself would take the emulator, even beside a real phone.
    ([SIMULATOR, PHONE], [], [*START, "co-android-R58N", "--serial", "R58N"]),
    ([SIMULATOR], [], [*START, "co-android-emulator-5554", "--serial", "emulator-5554"]),
    ([SIMULATOR, PHONE], ["--device", "phone"], [*START, "co-android-emulator-5554", "--serial", "emulator-5554"]),
    ([SIMULATOR, PHONE], ["--device", "R58N"], [*START, "co-android-R58N", "--serial", "R58N"]),
])
def test_the_real_phone_comes_first_unless_another_is_named(desk, phones, args, sent):
    desk.answers.update({"session": FREE, "devices": found(*phones)})
    assert runner.invoke(app, ["android", "screen", *args]).exit_code == 0
    assert desk.asked() == [["snapshot", "-i", *sent]]


def test_two_real_phones_ask_which(desk):
    desk.answers.update({"session": FREE, "devices": found(PHONE, {**PHONE, "id": "R2", "name": "Mi 17"})})
    error = failure("android", "screen")
    assert "Pixel 9, Mi 17" in error and '--device "Pixel 9"' in error and desk.asked() == []


def test_a_simulator_that_is_off_is_not_started_in_place_of_a_phone(desk):
    desk.answers.update({"session": FREE, "devices": found({**SIMULATOR, "booted": False})})
    assert "No iPhone found" in failure("iphone", "screen") and desk.asked() == []


def test_close_lets_go_of_cos_own_phone_only(desk):
    runner.invoke(app, ["android", "close"])
    assert desk.asked() == [["close", "--session", "co-android-R58N"]]


def test_devices_puts_real_phones_first(desk):
    desk.answers["devices"] = found(SIMULATOR, PHONE)
    listed = json.loads(runner.invoke(app, ["android", "devices"]).stdout)
    assert [(one["name"], one["real"]) for one in listed] == [("Pixel 9", True), ("phone", False)]


@pytest.mark.parametrize("adb, says", [
    ("List of devices attached\nR58N\tunauthorized\n", "Allow USB debugging"), ("List of devices attached\n", "Developer options")])
def test_no_phone_says_what_to_do_on_the_phone(desk, adb, says):
    desk.answers = {"adb": adb, "session": FREE, "devices": found()}
    error = failure("android", "screen")
    assert says in error and error.endswith("Next: co android devices")


@pytest.mark.parametrize("message, says", [
    ("adb not found in PATH.", "brew install --cask android-platform-tools"),
    ('Selector did not match: text="x". Not dispatched.', "Next: co android screen"),
    ("Selector did not match: focused=true editable=true.", "Name one with --into"),
    ('Selector matched 2 distinct actionable elements: text="Search". Next: Act on one ref with a command that takes refs, '
     'such as press: @e13-s2 [cell] "Search"; @e16-s2 [search] "Search"', 'use one of these: @e13-s2 [cell] "Search"'),
    ("The app is gone. Run snapshot -i to see it.", "Run co android screen to see it."),
])
def test_failures_name_a_next_step_in_co_words(desk, message, says):
    desk.answers["press"] = fails("COMMAND_FAILED", message)
    error = failure("android", "tap", "x", "--yes")
    assert says in error and "snapshot" not in error and "/tmp/x.ndjson" not in error


def test_the_first_open_on_an_iphone_builds_the_helper_app_first(desk):
    # Seen on a simulator: open came back at once, then the read behind it gave up while Xcode was still building.
    desk.answers["session"] = FREE
    desk.answers["devices"] = found({**PHONE, "platform": "ios", "id": "U1", "name": "Mine"})
    assert runner.invoke(app, ["iphone", "open", "com.apple.Preferences", "--yes"]).exit_code == 0
    assert [asked[0] for asked in desk.asked()] == ["prepare", "open", "snapshot"]
    assert desk.asked()[0][-2:] == ["--udid", "U1"]
    desk.calls.clear()
    desk.answers["session"] = HELD
    runner.invoke(app, ["iphone", "back", "--yes"])
    assert [asked[0] for asked in desk.asked()] == ["back", "snapshot"]


def test_home_does_not_look_because_looking_would_bring_the_app_back(desk):
    # Seen on an iPhone simulator: the read after home printed Settings again, now in front once more.
    assert "On the home screen" in runner.invoke(app, ["iphone", "home", "--yes"]).stdout
    assert [asked[0] for asked in desk.asked()] == ["home"]


def test_a_missing_tool_names_its_install(desk):
    desk.missing.add("agent-device")
    assert failure("iphone", "screen").endswith("npm install -g agent-device")
    desk.missing.add("scrcpy")
    assert failure("android", "live").endswith("brew install scrcpy")


def test_agent_device_gets_its_settings_and_none_of_cos_keys(monkeypatch):
    monkeypatch.setenv("AGENT_DEVICE_IOS_TEAM_ID", "TEAM")
    monkeypatch.setenv("OPENONION_API_KEY", "fake-secret")
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setitem(environment._loaded, "AGENT_DEVICE_IOS_TEAM_ID", "TEAM")
    monkeypatch.setitem(environment._loaded, "OPENONION_API_KEY", "fake-secret")
    sent = phone._environment()
    assert sent["AGENT_DEVICE_IOS_TEAM_ID"] == "TEAM" and "OPENONION_API_KEY" not in sent


def test_screenshot_needs_a_png_name_in_a_folder_that_exists(desk, tmp_path):
    assert ".png" in failure("watch", "screenshot", str(tmp_path / "a.jpg")) and desk.calls == []
    assert "No folder" in failure("android", "screenshot", str(tmp_path / "no" / "a.png")) and desk.calls == []
    result = runner.invoke(app, ["android", "screenshot", str(tmp_path / "a.png")])
    assert result.stdout.strip() == str((tmp_path / "a.png").resolve())


class Window:
    def __init__(self, exited, said=""):
        self.exited, self.said = exited, said

    def __call__(self, command, stdout, **kwargs):
        self.command = command
        stdout.write(self.said)
        return self

    def poll(self):
        return self.exited


def test_android_live_leaves_the_window_open_or_says_why_it_closed(desk, monkeypatch):
    monkeypatch.setattr(phone.time, "sleep", lambda seconds: None)
    window = Window(None)
    monkeypatch.setattr(phone.subprocess, "Popen", window)
    assert runner.invoke(app, ["android", "live", "--device", "Pixel 9"]).exit_code == 0
    assert window.command[-2:] == ["--serial", "R58N"]
    monkeypatch.setattr(phone.subprocess, "Popen", Window(1, "INFO: hi\nERROR: Could not find any ADB device\n"))
    assert "Could not find any ADB device" in failure("android", "live")


def paired(*devices):
    def answer(command):
        path = command[command.index("--json-output") + 1]
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"result": {"devices": list(devices)}}, handle)
        return ""
    return answer


def test_watch_takes_a_picture_and_opens_the_live_window(desk, tmp_path):
    desk.answers["devicectl"] = paired(WATCH)
    picture = tmp_path / "watch.png"
    assert runner.invoke(app, ["watch", "screenshot", str(picture)]).exit_code == 0
    assert desk.asked()[-1][:7] == ["devicectl", "device", "capture", "screenshot", "--device", "CORE-1", "--destination"]
    assert runner.invoke(app, ["watch", "live"]).exit_code == 0
    assert desk.calls[-1][0] == ["open", "devices://device/open?id=CORE-1"]


def test_xcode_27_is_read_by_its_new_names_and_its_simulators_are_left_out(desk):
    def watch(name, fidelity):
        return {"identifier": name, "properties": {
            "hardware": {"osPlatform": "watchOS", "fidelity": fidelity, "udid": "U", "marketingName": "Watch"},
            "software": {"osVersionNumber": {"stringValue": "27.1"}}, "state": {"name": name}}}

    desk.answers["devicectl"] = paired(watch("Pretend", "simulated"), watch("Mine", "physical"))
    listed = json.loads(runner.invoke(app, ["watch", "devices"]).stdout)
    assert [(one["name"], one["system"]) for one in listed] == [("Mine", "27.1")]


def test_iphone_live_wants_an_iphone_not_a_watch(desk):
    desk.answers["devicectl"] = paired(WATCH)
    assert "No iPhone found" in failure("iphone", "live")


def test_two_watches_ask_which(desk):
    desk.answers["devicectl"] = paired(WATCH, {**WATCH, "identifier": "CORE-2", "deviceProperties": {"name": "Old"}})
    assert "Sam's Watch, Old" in failure("watch", "live")


def test_an_older_xcode_says_where_the_live_window_comes_from(desk):
    desk.answers["devicectl"] = paired(WATCH)
    desk.answers["open"] = SimpleNamespace(returncode=1, stdout="", stderr="No application knows how to open URL")
    assert "Xcode 27" in failure("watch", "live")


def test_off_a_mac_the_apple_parts_say_so(desk):
    desk.missing.add("xcrun")
    assert "Mac with Xcode 27" in failure("watch", "devices")
