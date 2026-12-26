"""`co health` (#4347), offline: an Apple Health export, with invented records in the real layout."""

import json
import os
import zipfile

import pytest
from typer.testing import CliRunner

from connectonion.cli.main import app

runner = CliRunner()
DTD = '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE HealthData [\n<!ELEMENT HealthData (ExportDate,Me,Record*)>\n{}]>\n'
SYDNEY = '<MetadataEntry key="HKTimeZone" value="Australia/Sydney"/>'


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(tmp_path / "co"))
    return tmp_path


def co(*words, ok=True):
    result = runner.invoke(app, ["health", *map(str, words)])
    assert (result.exit_code == 0) is ok, result.output
    return json.loads(result.stdout) if ok else str(result.exception)


def record(kind, source, begins, ends, value, more="", unit="count"):
    return (f'<Record type="HK{kind}" sourceName="{source}" unit="{unit}" startDate="{begins} +1100" '
            f'endDate="{ends} +1100" value="{value}">{more}</Record>')


def steps(source, begins, ends, value):
    return record("QuantityTypeIdentifierStepCount", source, begins, ends, value)


def sleep(source, begins, ends, stage):
    return record("CategoryTypeIdentifierSleepAnalysis", source, begins, ends, "HKCategoryValueSleepAnalysis" + stage)


def weight(when, value, unit="kg"):
    return record("QuantityTypeIdentifierBodyMass", "Scale", when, when, value, unit=unit)


def run(source, begins, ends, inside="", more='durationUnit="min" duration="30"'):
    return (f'<Workout workoutActivityType="HKWorkoutActivityTypeRunning" {more} sourceName="{source}" '
            f'startDate="{begins} +1100" endDate="{ends} +1100">\n{inside}\n</Workout>')


def document(*records, made="2026-12-20 21:04:00 +1100", head=DTD.format("")):
    return (f'{head}<HealthData locale="en_AU">\n<ExportDate value="{made}"/>\n' + "\n".join(records) + "\n</HealthData>\n")


def export(folder, *records, name="export.xml", **more):
    path = folder / "export.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("apple_health_export/export_cda.xml", "<ClinicalDocument/>")
        archive.writestr(f"apple_health_export/{name}", document(*records, **more))
    return path


def load(folder, *records, zone="Australia/Sydney", kinds=(), **more):
    return co("import", export(folder, *records, **more), "--tz", zone, *(word for kind in kinds for word in ("--kind", kind)))


WALK = steps("Watch", "2026-12-20 08:00:00", "2026-12-20 08:10:00", 1000)


# -- Counting -------------------------------------------------------------------------

def test_a_walk_recorded_by_watch_and_phone_counts_once(folder):
    load(folder, WALK, steps("Phone", "2026-12-20 08:01:00", "2026-12-20 08:09:00", 980))
    assert co("list", "steps")["steps"] == [
        {"day": "2026-12-20", "steps": 1000, "source": "Watch", "also_counted_by_another_device": 980}]


def test_the_phone_counts_while_the_watch_is_off(folder):
    load(folder, WALK, steps("Phone", "2026-12-20 19:00:00", "2026-12-20 19:05:00", 500))
    assert co("summary")["steps"] == {"days": 1, "total": 1500, "average_a_day": 1500}


def test_an_app_that_writes_one_total_for_the_day_adds_nothing(folder):
    load(folder, WALK, steps("App", "2026-12-20 00:00:00", "2026-12-20 23:59:00", 990))
    assert co("summary")["steps"]["total"] == 1000


def test_steps_of_one_device_that_overlap_are_all_its_own(folder):
    load(folder, WALK, steps("Watch", "2026-12-20 08:05:00", "2026-12-20 08:15:00", 400))
    assert co("summary")["steps"]["total"] == 1400


def test_a_workout_saved_by_two_apps_is_one_workout(folder):
    load(folder, run("Watch", "2026-12-19 17:00:00", "2026-12-19 17:30:00"),
         run("Strava", "2026-12-19 17:00:30", "2026-12-19 17:30:30"), run("Watch", "2026-12-20 07:00:00", "2026-12-20 07:30:00"))
    assert co("summary")["workouts"]["count"] == 2


def test_a_night_belongs_to_the_morning_and_a_nap_is_its_own_sleep(folder):
    load(folder, sleep("Watch", "2026-12-18 22:50:00", "2026-12-18 23:40:00", "AsleepCore"),
         sleep("Watch", "2026-12-18 23:40:00", "2026-12-19 00:10:00", "Awake"),
         sleep("Watch", "2026-12-19 00:10:00", "2026-12-19 06:10:00", "AsleepDeep"),
         sleep("Watch", "2026-12-19 14:00:00", "2026-12-19 14:30:00", "AsleepREM"))
    nap, night = co("list", "sleep")["sleep"]
    assert (nap["day"], nap["asleep_hours"]) == ("2026-12-19", 0.5)
    assert (night["day"], night["from"], night["asleep_hours"], night["awake_hours"]) == (
        "2026-12-19", "2026-12-18 22:50", 6.83, 0.5)
    assert co("summary")["sleep"]["nights"] == 1


def test_a_night_and_its_stages_from_one_app_are_not_added_up(folder):
    load(folder, sleep("App", "2026-12-19 23:00:00", "2026-12-20 07:00:00", "AsleepUnspecified"),
         sleep("App", "2026-12-20 01:00:00", "2026-12-20 02:00:00", "AsleepDeep"),
         sleep("Phone", "2026-12-19 22:30:00", "2026-12-20 07:00:00", "InBed"))
    (night,) = co("list", "sleep")["sleep"]
    assert (night["asleep_hours"], night["deep_hours"], night["in_bed_hours"], night["source"]) == (8, 1, 8.5, "App")


def test_time_in_bed_alone_is_not_called_sleep(folder):
    load(folder, sleep("Phone", "2026-12-19 23:00:00", "2026-12-20 07:00:00", "InBed"))
    assert co("list", "sleep")["sleep"][0]["asleep_hours"] is None
    assert co("summary")["sleep"] == {"nights": 1, "average_in_bed_hours": 8}


# -- Days -----------------------------------------------------------------------------

def test_a_winter_evening_in_a_summer_export_stays_on_its_day(folder):
    """The export writes +1100 on every date, also in July, when Sydney is at +1000."""
    late = steps("Watch", "2026-07-02 00:30:00", "2026-07-02 00:40:00", 700)
    co("import", export(folder, late, sleep("Watch", "2026-12-20 01:00:00", "2026-12-20 02:00:00", "Asleep").replace(
        "></Record>", f">{SYDNEY}</Record>")))
    answer = co("list", "steps", "--since", "2026-07-01")
    assert (answer["time_zone"], answer["steps"][0]["day"]) == ("Australia/Sydney", "2026-07-01")


def test_a_zone_left_over_from_a_journey_is_not_used(folder):
    away = sleep("Watch", "2026-12-20 01:00:00", "2026-12-20 02:00:00", "Asleep")
    home = sleep("Watch", "2026-11-20 01:00:00", "2026-11-20 02:00:00", "Asleep")
    tag = lambda text, zone: text.replace("></Record>", f">{SYDNEY.replace('Australia/Sydney', zone)}</Record>")
    answer = co("import", export(folder, tag(home, "Australia/Sydney"), tag(away, "Europe/Paris"), tag(away, "No/Where")))
    assert answer["time_zone"] == "Australia/Sydney"


def test_the_week_ends_on_the_day_of_the_export(folder):
    load(folder, WALK, steps("Watch", "2026-12-13 08:00:00", "2026-12-13 08:10:00", 9))
    answer = co("summary", "--until", "2027-05-01")
    assert (answer["from"], answer["to"], answer["steps"]["total"]) == ("2026-12-14", "2026-12-20", 1000)


# -- Reading the file -----------------------------------------------------------------

def test_the_file_is_found_whatever_language_names_it(folder):
    assert load(folder, WALK, name="导出.xml")["imported"]["steps"]["records"] == 1


def test_a_broken_format_description_does_not_stop_the_import(folder):
    assert load(folder, WALK, head=DTD.format("> >\n"))["imported"]["steps"]["records"] == 1


def test_statistics_with_two_start_dates_are_read(folder):
    dates = 'startDate="2026-12-20 07:00:00 +1100" startDate="2026-12-20 07:30:00 +1100"'
    load(folder, run("Watch", "2026-12-20 07:00:00", "2026-12-20 07:30:00", inside=(
        f'<WorkoutStatistics type="HKQuantityTypeIdentifierDistanceWalkingRunning" {dates} sum="3" unit="mi"/>\n'
        f'<WorkoutStatistics type="HKQuantityTypeIdentifierActiveEnergyBurned" {dates} sum="310.4" unit="Cal"/>')))
    (one,) = co("list", "workouts")["workouts"]
    assert (one["distance_km"], one["energy_kcal"], one["minutes"]) == (4.83, 310, 30)


def test_an_older_workout_carries_its_own_totals(folder):
    load(folder, run("Watch", "2026-12-20 07:00:00", "2026-12-20 07:45:00", more='totalDistance="5.2" totalDistanceUnit="km" '
                     'totalEnergyBurned="300" totalEnergyBurnedUnit="kcal"'))
    (one,) = co("list", "workouts")["workouts"]
    assert (one["type"], one["distance_km"], one["energy_kcal"], one["minutes"]) == ("Running", 5.2, 300, 45)


def test_a_file_cannot_define_entities(folder):
    path = folder / "export.xml"
    path.write_text(document(steps("&big;", "2026-12-20 08:00:00", "2026-12-20 08:10:00", 1),
                             head=DTD.format('<!ENTITY big "aaaaaaaa">\n')), encoding="utf-8")
    assert "undefined entity" in co("import", path, ok=False)


def test_pounds_become_kilograms(folder):
    load(folder, weight("2026-12-01 07:00:00", 180, "lb"), weight("2026-12-20 07:00:00", 80))
    assert co("summary", "--days", 30)["weight"] == {"measurements": 2, "latest_kg": 80, "change_kg": -1.65}


# -- Importing and forgetting ---------------------------------------------------------

def test_importing_twice_adds_nothing(folder):
    load(folder, WALK, WALK)
    assert load(folder, WALK, WALK)["imported"]["steps"] == {"records": 1, "before": 1, "newest": "2026-12-20"}


def test_a_later_import_replaces_only_the_kinds_it_names(folder):
    load(folder, WALK, weight("2026-12-20 07:00:00", 80))
    load(folder, weight("2026-12-20 07:00:00", 79), kinds=["weight"])
    answer = co("summary")
    assert (answer["steps"]["total"], answer["weight"]["latest_kg"], answer["weight"]["measurements"]) == (1000, 79, 1)


def test_heart_rate_is_kept_only_when_named(folder):
    beats = [record("QuantityTypeIdentifierHeartRate", "Watch", "2026-12-20 08:00:00", "2026-12-20 08:00:00", rate)
             for rate in (60, 90)]
    load(folder, *beats)
    assert "Next: co health import <export.zip> --kind heart" in co("list", "heart", ok=False)
    load(folder, *beats, kinds=["heart"])
    assert co("list", "heart")["heart"] == [{"day": "2026-12-20", "lowest": 60, "average": 75, "highest": 90, "readings": 2}]


def test_a_file_cut_short_leaves_the_earlier_import_alone(folder):
    load(folder, WALK)
    path = folder / "cut.xml"
    path.write_text(document(*[steps("Watch", "2026-12-19 08:00:00", "2026-12-19 08:10:00", n) for n in range(50)])[:-40],
                    encoding="utf-8")
    assert "cut short" in co("import", path, ok=False)
    assert co("summary")["steps"]["total"] == 1000


@pytest.mark.parametrize("broken", [("endDate=", "end="), ('value="1000"', 'value="many"')])
def test_a_record_without_a_date_or_a_number_leaves_the_earlier_import_alone(folder, broken):
    load(folder, WALK)
    assert "Nothing was changed. Next:" in co("import", export(folder, WALK.replace(*broken)), ok=False)
    assert co("summary")["steps"]["total"] == 1000


def test_many_unclosed_statistics_are_refused_and_do_not_hang(folder):
    path = folder / "export.xml"
    path.write_text(document('<WorkoutStatistics startDate="x" ' * 30000), encoding="utf-8")
    assert "Nothing was changed" in co("import", path, ok=False)


@pytest.mark.parametrize("name", ["missing.zip", "other.zip", "other.xml"])
def test_what_is_not_an_export_is_refused_before_anything_is_stored(folder, name):
    if name == "other.zip":
        with zipfile.ZipFile(folder / name, "w") as archive:
            archive.writestr("notes.xml", "<notes/>")
    if name == "other.xml":
        (folder / name).write_text("<notes/>", encoding="utf-8")
    assert "Next:" in co("import", folder / name, ok=False)
    assert "Nothing is imported yet" in co("summary", ok=False)
    assert not (folder / "co" / "health.db").exists()


def test_a_word_that_is_no_time_zone_is_refused(folder):
    assert "Next: use a name such as --tz Australia/Sydney" in co("import", export(folder, WALK), "--tz", "Mars/Base", ok=False)


@pytest.mark.skipif(os.name == "nt", reason="Windows has no owner-only file mode")
def test_only_the_owner_can_read_the_local_copy(folder):
    load(folder, WALK)
    assert (folder / "co" / "health.db").stat().st_mode & 0o777 == 0o600


def test_forget_leaves_nothing_behind(folder):
    load(folder, WALK)
    assert co("forget")["forgotten"] is True
    assert list((folder / "co").glob("health*")) == []
    assert co("forget")["forgotten"] is False
