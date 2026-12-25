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
WATCH = {"identifier": "CORE-1", "deviceProperties": {"name": "Aaron's Watch", "osVersionNumber": "27.1"},
         "hardwareProperties": {"platform": "watchOS", "reality": "physical", "udid": "UDID-1", "marketingName": "Watch"}}


def fails(code: str, message: str, hint: str = "Fix the command arguments."):
    return SimpleNamespace(returncode=1, stdout="", stderr=f"Error ({code}): {message} Next: {hint}\nLog: /tmp/x.ndjson\n")


@pytest.fixture
def desk(monkeypatch):
    """A computer whose programs a test can replace: the first word that matches answers."""
    desk = SimpleNamespace(calls=[], missing=set(), answers={})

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
    desk.asked = lambda: [command[1:] for command, _ in desk.calls]
    return desk


def failure(*args):
    error = runner.invoke(app, list(args)).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def session(name="android", platform="android"):
    return ["--platform", platform, "--session", f"co-{name}"]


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
    (fill, kwargs), (enter, _), _ = desk.calls
    assert fill[1:] == ["fill", "@e7", "--text-stdin", "--settle", *session()] and kwargs["input"] == "拿铁 --yes"
    assert enter[1:] == ["keyboard", "enter", *session()]


def test_type_without_a_field_uses_the_one_in_use(desk):
    runner.invoke(app, ["iphone", "type", "hi", "--yes"])
    assert desk.asked()[0][:2] == ["fill", "focused=true editable=true"]


def test_a_named_phone_gets_its_own_session(desk):
    runner.invoke(app, ["android", "screen", "--device", "Pixel 9"])
    assert desk.asked() == [["snapshot", "-i", "--platform", "android", "--session", "co-android-Pixel-9", "--device", "Pixel 9"]]


def test_naming_the_phone_only_sometimes_stays_in_the_session_that_has_it(desk):
    busy = fails("DEVICE_IN_USE", 'Device is already in use by session "co-android". Not dispatched.')
    desk.answers["co-android-phone"] = busy
    result = runner.invoke(app, ["android", "screen", "--device", "phone"])
    assert result.exit_code == 0 and desk.asked()[-1] == ["snapshot", "-i", *session()]


def test_someone_elses_session_is_left_alone(desk):
    desk.answers["snapshot"] = fails("DEVICE_IN_USE", 'Device is already in use by session "qa".')
    assert "qa" in failure("android", "screen") and len(desk.calls) == 1


def test_devices_puts_real_phones_first(desk):
    desk.answers["devices"] = json.dumps({"data": {"devices": [SIMULATOR, PHONE]}})
    found = json.loads(runner.invoke(app, ["android", "devices"]).stdout)
    assert [(one["name"], one["real"]) for one in found] == [("Pixel 9", True), ("phone", False)]


@pytest.mark.parametrize("adb, says", [
    ("List of devices attached\nR58N\tunauthorized\n", "Allow USB debugging"), ("List of devices attached\n", "Developer options")])
def test_no_phone_says_what_to_do_on_the_phone(desk, adb, says):
    desk.answers["snapshot"] = fails("DEVICE_NOT_FOUND", "No devices found.")
    desk.answers["/bin/adb"] = desk.answers["adb"] = adb
    error = failure("android", "screen")
    assert says in error and error.endswith("Next: co android devices")


@pytest.mark.parametrize("message, says", [
    ("adb not found in PATH.", "brew install --cask android-platform-tools"),
    ('Selector did not match: text="x". Not dispatched.', "Next: co android screen"),
    ("The app is gone. Run snapshot -i to see it.", "Run co android screen to see it."),
])
def test_failures_name_a_next_step_in_co_words(desk, message, says):
    desk.answers["press"] = fails("COMMAND_FAILED", message)
    error = failure("android", "tap", "x", "--yes")
    assert says in error and "snapshot" not in error and "/tmp/x.ndjson" not in error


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


def test_screenshot_needs_a_folder_that_exists(desk, tmp_path):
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
    desk.answers["devices"] = json.dumps({"data": {"devices": [PHONE]}})
    assert runner.invoke(app, ["android", "live", "--device", "Pixel 9"]).exit_code == 0
    assert window.command[-2:] == ["--serial", "R58N"]
    monkeypatch.setattr(phone.subprocess, "Popen", Window(1, "INFO: hi\nERROR: Could not find any ADB device\n"))
    assert "Could not find any ADB device" in failure("android", "live")


def paired(*found):
    def answer(command):
        path = command[command.index("--json-output") + 1]
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"result": {"devices": list(found)}}, handle)
        return ""
    return answer


def test_watch_takes_a_picture_and_opens_the_live_window(desk, tmp_path):
    desk.answers["devicectl"] = paired(WATCH)
    picture = tmp_path / "watch.png"
    assert runner.invoke(app, ["watch", "screenshot", str(picture)]).exit_code == 0
    assert desk.asked()[-1][:7] == ["devicectl", "device", "capture", "screenshot", "--device", "CORE-1", "--destination"]
    assert runner.invoke(app, ["watch", "live"]).exit_code == 0
    assert desk.calls[-1][0] == ["open", "devices://device/open?id=CORE-1"]


def test_iphone_live_wants_an_iphone_not_a_watch(desk):
    desk.answers["devicectl"] = paired(WATCH)
    assert "No iPhone found" in failure("iphone", "live")


def test_two_watches_ask_which(desk):
    desk.answers["devicectl"] = paired(WATCH, {**WATCH, "identifier": "CORE-2", "deviceProperties": {"name": "Old"}})
    assert "Aaron's Watch, Old" in failure("watch", "live")


def test_an_older_xcode_says_where_the_live_window_comes_from(desk):
    desk.answers["devicectl"] = paired(WATCH)
    desk.answers["open"] = SimpleNamespace(returncode=1, stdout="", stderr="No application knows how to open URL")
    assert "Xcode 27" in failure("watch", "live")


def test_off_a_mac_the_apple_parts_say_so(desk):
    desk.missing.add("xcrun")
    assert "Mac with Xcode 27" in failure("watch", "devices")
