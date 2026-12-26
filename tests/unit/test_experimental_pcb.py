"""`co pcb` (#4303), offline: KiCad's command is replaced by one that writes the kind of files KiCad 10 writes."""

import csv
import json
import subprocess
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api, pcb
from connectonion.cli.main import app

runner = CliRunner()
LAYOUT = '''(kicad_pcb (version 20221018)
  (layers
    (0 "F.Cu" signal)
    (1 "In1.Cu" power "Ground")
    (31 "B.Cu" signal)
    (38 "B.Mask" user)
  )
)'''
JOB = {"GeneralSpecs": {"Size": {"X": 29.26, "Y": 20.37}, "LayerNumber": 3, "BoardThickness": 1.6}}
PARTS = ('"Comment","Designator","Footprint","LCSC Part #","Quantity"\n'
         '"0.1uF","C1,C2","C_0603","C307331","2"\n"HT42B534","U1","SOP-8","","1"\n')
POSITIONS = 'Ref,Val,Package,PosX,PosY,Rot,Side\n"C1","0.1uF","C_0603",72.390000,-83.412500,180.000000,top\n'


def problem(rule, severity="error", item="Pad 1 [VDD] of C7 on F.Cu"):
    return {"type": rule, "severity": severity, "description": f"About {rule}",
            "items": [{"description": item, "pos": {"x": 86.7675, "y": 97.79}, "uuid": "1"}]}


@pytest.fixture
def kicad(monkeypatch, tmp_path):
    """KiCad as a fake program. kicad.calls holds what it was asked; the reports and the version can be replaced."""
    fake = SimpleNamespace(version="10.0.9", calls=[], fail=None, folder=tmp_path / "my board", erc=[], drc={
        "violations": [], "unconnected_items": [], "schematic_parity": []})
    fake.folder.mkdir()
    fake.project = fake.folder / "usb light.kicad_pro"
    for end, text in {".kicad_pro": "{}", ".kicad_pcb": LAYOUT, ".kicad_sch": "(kicad_sch)"}.items():
        fake.project.with_suffix(end).write_text(text, encoding="utf-8")

    def write(args):
        target = Path(args[args.index("--output") + 1])
        if args[1:3] == ["sch", "erc"]:
            target.write_text(json.dumps({"sheets": [{"path": "/", "violations": fake.erc}]}), encoding="utf-8")
        elif args[1:3] == ["pcb", "drc"]:
            target.write_text(json.dumps(fake.drc), encoding="utf-8")
        elif args[1:3] == ["pcb", "render"]:
            target.write_bytes(b"picture")
        elif args[3] == "gerbers":
            (target / "usb light-F_Cu.gtl").write_text("copper", encoding="utf-8")
            (target / "usb light-job.gbrjob").write_text(json.dumps(JOB), encoding="utf-8")
        elif args[3] == "drill":
            (target / "usb light-PTH.drl").write_text("holes", encoding="utf-8")
        else:
            target.write_text(PARTS if args[3] == "bom" else POSITIONS, encoding="utf-8")

    def run(args, **_):
        if args[1:] == ["version"]:
            return SimpleNamespace(returncode=0, stdout=fake.version + "\n", stderr="")
        fake.calls.append(args[1:])
        if fake.fail:
            return SimpleNamespace(returncode=3, stdout="", stderr=fake.fail)
        write(args)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(pcb.shutil, "which", lambda name: "kicad-cli")
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.chdir(tmp_path)
    return fake


def co(*args):
    result = runner.invoke(app, ["pcb", *map(str, args)])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["pcb", *map(str, args)]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_check_joins_both_reports_and_names_the_part_and_place(kicad):
    kicad.erc = [problem("pin_not_connected", item="Symbol U1 Pin 3")]
    kicad.drc["violations"] = [problem("silk_overlap", "warning"), problem("shorting_items")]
    kicad.drc["unconnected_items"] = [problem("unconnected_items")]
    answer = co("check", kicad.project)
    assert (answer["errors"], answer["warnings"], answer["warning_rules"]) == (3, 1, {"silk_overlap": 1})
    assert [one["rule"] for one in answer["problems"]] == ["pin_not_connected", "shorting_items", "unconnected_items"]
    assert [one["where"] for one in answer["problems"]] == ["schematic /", "board", "board"]
    assert answer["problems"][1]["at"] == ["Pad 1 [VDD] of C7 on F.Cu at 86.7675, 97.79 mm"]


def test_a_rule_broken_many_times_is_counted_and_listed_whole_only_when_asked(kicad):
    kicad.drc["violations"] = [problem("drill_out_of_range")] * 183 + [problem("shorting_items")]
    answer = co("check", kicad.project)
    assert answer["error_rules"] == {"drill_out_of_range": 183, "shorting_items": 1}
    assert [one["rule"] for one in answer["problems"]] == ["drill_out_of_range"] * pcb.SHOWN + ["shorting_items"]
    assert len(co("check", kicad.project, "--all")["problems"]) == 184


def test_copper_areas_are_filled_again_for_the_check_and_for_the_zip(kicad):
    co("pack", kicad.project)
    drc = next(call for call in kicad.calls if call[:2] == ["pcb", "drc"])
    gerbers = next(call for call in kicad.calls if call[2] == "gerbers")
    assert "--refill-zones" in drc and "--check-zones" in gerbers
    assert "--save-board" not in drc


def test_a_schematic_without_a_board_is_checked_alone(kicad):
    kicad.project.with_suffix(".kicad_pcb").unlink()
    assert co("check", kicad.project)["board"] is None
    assert [call[:2] for call in kicad.calls] == [["sch", "erc"]]
    assert "there is no board yet" in failure("pack", kicad.project)


def test_a_board_without_a_schematic_is_checked_and_packed_without_a_parts_list(kicad):
    kicad.project.with_suffix(".kicad_sch").unlink()
    board = kicad.project.with_suffix(".kicad_pcb")
    assert co("check", board)["schematic"] is None
    assert all("--schematic-parity" not in call for call in kicad.calls)
    answer = co("pack", board)
    assert answer["parts"] is None and Path(answer["upload"]).exists()


def test_pack_zips_every_copper_layer_under_names_a_factory_accepts(kicad):
    answer = co("pack", kicad.project, "--output", "out")
    layers = next(call for call in kicad.calls if call[2] == "gerbers")
    layers = layers[layers.index("--layers") + 1].split(",")
    assert layers[:3] == ["F.Cu", "In1.Cu", "B.Cu"] and "Edge.Cuts" in layers
    names = zipfile.ZipFile(answer["upload"]).namelist()
    assert sorted(names) == ["usb-light-F_Cu.gtl", "usb-light-PTH.drl", "usb-light-job.gbrjob"]
    assert (answer["size_mm"], answer["copper_layers"], answer["thickness_mm"]) == ([29.26, 20.37], 3, 1.6)


@pytest.mark.parametrize("layers", ['(layers (0 "F.Cu" signal) (1 "In1.Cu" signal) (31 "B.Cu" signal) (38 "B.Mask" user))',
                                    "(layers\n    (0 F.Cu signal)\n    (1 In1.Cu signal)\n    (31 B.Cu signal)\n  )"])
def test_no_copper_layer_is_lost_however_the_list_is_written(kicad, layers):
    kicad.project.with_suffix(".kicad_pcb").write_text(f"(kicad_pcb {layers})", encoding="utf-8")
    co("pack", kicad.project)
    call = next(call for call in kicad.calls if call[2] == "gerbers")
    assert call[call.index("--layers") + 1].startswith("F.Cu,In1.Cu,B.Cu,")


def test_a_board_whose_copper_layers_cannot_be_read_makes_no_zip(kicad):
    kicad.project.with_suffix(".kicad_pcb").write_text("(kicad_pcb (layers))", encoding="utf-8")
    assert "no zip was made" in failure("pack", kicad.project)
    assert not list(Path("order").glob("*.zip"))


def test_parts_and_positions_have_the_factorys_columns(kicad):
    answer = co("pack", kicad.project, "--part-field", "JLC")
    assert answer["parts_without_number"] == 1
    bom = next(call for call in kicad.calls if call[2] == "bom")
    assert "Value,Reference,Footprint,JLC,${QUANTITY}" in bom
    [row] = csv.DictReader(Path(answer["positions"]).open(encoding="utf-8"))
    assert (row["Designator"], row["Mid X"], row["Rotation"], row["Layer"]) == ("C1", "72.390000", "180.000000", "top")


def test_pack_still_makes_the_zip_when_errors_remain_and_says_so(kicad):
    kicad.drc["violations"] = [problem("shorting_items")]
    answer = co("pack", kicad.project)
    assert answer["check"]["errors"] == 1 and "judge them before ordering" in answer["note"]
    assert Path(answer["upload"]).exists()


def test_a_picture_is_named_after_the_board_and_side(kicad):
    assert co("picture", kicad.project, "--side", "bottom")["picture"] == "usb light-bottom.png"
    assert Path("usb light-bottom.png").read_bytes() == b"picture"


@pytest.mark.parametrize("args,said", [
    (["picture", "BOARD", "--side", "inside"], "--side top"), (["picture", "BOARD", "-o", "a.gif"], "--output a.png"),
    (["pack", "BOARD", "--for", "someone"], "--for jlcpcb"), (["check", "missing.kicad_pcb"], "no such file"),
    (["check", "old.pro"], "KiCad 5"),
])
def test_wrong_input_is_refused_before_kicad_is_asked(kicad, args, said):
    assert said in failure(*[kicad.project if arg == "BOARD" else arg for arg in args])
    assert not kicad.calls


@pytest.mark.parametrize("version", ["9.0.9", "", "nightly"])
def test_a_kicad_that_cannot_refill_copper_areas_is_refused(kicad, version):
    kicad.version = version
    assert "KiCad 10 or newer" in failure("pack", kicad.project)
    assert not kicad.calls and not Path("order").exists()


def test_without_kicad_it_says_how_to_get_it(kicad, monkeypatch, tmp_path):
    monkeypatch.setattr(pcb.shutil, "which", lambda name: None)
    monkeypatch.setattr(pcb, "MAC", tmp_path / "none")
    monkeypatch.setattr(pcb, "WINDOWS", tmp_path / "none")
    assert "co pcb --help" in failure("check", kicad.project)
    installed = tmp_path / "KiCad" / "10.0" / "bin" / "kicad-cli.exe"
    installed.parent.mkdir(parents=True)
    installed.touch()
    monkeypatch.setattr(pcb, "WINDOWS", tmp_path / "KiCad")
    assert co("check", kicad.project)["errors"] == 0


def test_kicads_own_reason_is_passed_on_when_it_cannot_read_the_file(kicad):
    kicad.fail = "Failed to load board: Expecting face, size in line 98"
    said = failure("check", kicad.project.with_suffix(".kicad_pcb"))
    assert "sch erc" in said and "line 98" in said and "Next: open the file in KiCad" in said
