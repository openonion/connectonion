"""`co museum` (#4329), offline. The answers are cut from what the museums' APIs said on 2026-12-26."""

import io
import json
import zipfile
from types import SimpleNamespace
from urllib.parse import urlparse

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
TRICERATOPS = "d8c623be-4ebc-11ea-b77f-2e728ce88125"
APE = "067ec59e-cce2-43c5-b532-535dd387e748"
DEER = "fcc69841-d8be-4103-be0f-143e374c9ce6"


def row(title, code, name, kind, quality, usage="Download3D"):
    return {"title": title, "content": {
        "uri": f"https://3d-api.si.edu/content/document/3d_package:{code}/resources/{name}", "quality": quality,
        "usage": usage, "model_type": kind, "file_type": name[-3:], "model_url": f"3d_package:{code}"}}


ROWS = [
    row("Triceratops horridus Marsh, 1889", TRICERATOPS, "Triceratops-high.glb", "glb", "AR", usage="Web3D"),
    row("Triceratops horridus Marsh, 1889", TRICERATOPS, "Triceratops-full-obj.zip", "obj", "Full_resolution"),
    row("Triceratops horridus Marsh, 1889", TRICERATOPS, "Triceratops-150k-obj.zip", "obj", "Low_resolution"),
    row("White-tailed Deer: Skull and Mandible", DEER, "Deer_mandible.zip", "stl", "Watertight"),
    row("White-tailed Deer: Skull and Mandible", DEER, "Deer_skull.zip", "stl", "Watertight"),
    row("White-tailed Deer: Skull and Mandible", DEER, "Deer-obj.zip", "obj", "Low_resolution"),
    row("Pongo abelii: MT5 Right", APE, "USNM143587_mt5_right.ply", "ply", "Full_resolution"),
]
VAN_GOGH = {
    "objectID": 436524, "isPublicDomain": True, "title": "Sunflowers", "artistDisplayName": "Vincent van Gogh",
    "primaryImage": "https://images.metmuseum.org/CRDImages/ep/original/DP-41223-001.jpg", "additionalImages": [],
    "objectDate": "1887", "medium": "Oil on canvas", "creditLine": "Rogers Fund, 1949", "culture": "",
    "objectURL": "https://www.metmuseum.org/art/collection/search/436524", "rightsAndReproduction": ""}
NOLDE = {**VAN_GOGH, "objectID": 480725, "isPublicDomain": False, "title": "Large Sunflowers", "primaryImage": "",
         "artistDisplayName": "Emil Nolde", "objectURL": "https://www.metmuseum.org/art/collection/search/480725"}


def zipped(**members):
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as archive:
        for name, text in members.items():
            archive.writestr(name.replace("_", "."), text)
    return packed.getvalue()


@pytest.fixture
def museums(monkeypatch):
    """Both museums. museums.calls holds what was asked, museums.file is what every download returns."""
    museums = SimpleNamespace(calls=[], down=None, file=zipped(thing_obj="v 0 0 0", thing_mtl=""),
                              paintings={"436524": VAN_GOGH, "480725": NOLDE}, rows=ROWS)

    def respond(method, url, params=None, **kwargs):
        museums.calls.append((url, params))
        if museums.down:
            raise museums.down
        if "file/search" in url:
            rows = [one for one in museums.rows if params.get("q", "").lower() in one["title"].lower()
                    and all(one["content"][name] == params[name] for name in ("model_type", "model_url") if name in params)]
            return httpx.Response(200, json={"rows": rows, "rowCount": len(rows)})
        if "/search" in url:
            found = [436524, 480725] if params["q"] == "sunflowers" else None
            return httpx.Response(200, json={"total": 153 if found else 0, "objectIDs": found})
        painting = museums.paintings.get(url.rsplit("/", 1)[-1])
        return httpx.Response(200, json=painting) if painting else httpx.Response(404, json={"message": "not found"})

    def stream(method, url, **kwargs):
        museums.calls.append((url, None))
        content = museums.file
        transport = httpx.MockTransport(lambda request: httpx.Response(200, content=content))
        return httpx.Client(transport=transport).stream(method, url)

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(httpx, "stream", stream)
    return museums


def museum(*args):
    result = runner.invoke(app, ["museum", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["museum", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_a_search_for_models_puts_objects_made_for_printing_first(museums):
    found = museum("search", "r", "--3d")["objects"]
    assert [(one["id"], one["formats"]) for one in found] == [
        (DEER, ["stl", "obj"]), (TRICERATOPS, ["obj"]), (APE, ["ply"])]
    assert all("metmuseum" not in url for url, _ in museums.calls)


def test_an_object_that_only_has_a_ply_is_found_and_downloaded(museums, tmp_path):
    assert museum("search", "pongo", "--3d")["objects"][0]["formats"] == ["ply"]
    assert museum("download", APE, "-o", str(tmp_path))["saved"] == [str(tmp_path / "USNM143587_mt5_right.ply")]


def test_a_search_without_a_choice_asks_both_museums(museums):
    museums.rows = [row("Sunflowers in bronze", DEER, "bronze-obj.zip", "obj", "Low_resolution")]
    assert [one["museum"] for one in museum("search", "sunflowers")["objects"]] == ["Smithsonian", "The Met", "The Met"]


def test_every_result_carries_its_licence_and_link(museums):
    for one in museum("search", "sunflowers", "--from", "met")["objects"] + museum("search", "deer", "--3d")["objects"]:
        assert one["licence"] and one["link"].startswith("https://")


def test_a_painting_without_an_open_picture_says_so_in_the_search(museums):
    answer = museum("search", "sunflowers", "--from", "met", "-n", "2")
    assert [(one["maker"], one["open"], one["formats"]) for one in answer["objects"]] == [
        ("Vincent van Gogh", True, ["jpg"]), ("Emil Nolde", False, [])]
    assert answer["more"] is True


def test_a_result_the_met_no_longer_has_does_not_spoil_the_search(museums):
    del museums.paintings["480725"]
    assert [one["maker"] for one in museum("search", "sunflowers", "--from", "met")["objects"]] == ["Vincent van Gogh"]


def test_nothing_found_is_an_empty_list(museums):
    assert museum("search", "zzzz") == {"objects": [], "more": False}


def test_a_museum_that_is_not_there_is_refused_before_anything_is_asked(museums):
    assert "smithsonian, met" in failure("search", "vase", "--from", "louvre")
    assert "no 3D models" in failure("search", "vase", "--from", "met", "--3d")
    assert museums.calls == []


def test_show_lists_the_downloads_and_leaves_out_the_previews(museums):
    assert [one["file"] for one in museum("show", f"3d_package:{TRICERATOPS}")["files"]] == [
        "Triceratops-full-obj.zip", "Triceratops-150k-obj.zip"]


@pytest.mark.parametrize("identifier", ["triceratops", "../objects", "436524/x"])
def test_what_is_not_an_object_id_is_refused_before_anything_is_asked(museums, identifier):
    assert "is not an object ID" in failure("show", identifier)
    assert museums.calls == []


def test_an_object_nobody_has_is_named(museums):
    assert "The Met has no object 1." in failure("show", "1")
    assert "no 3D files" in failure("show", "00000000-4ebc-11ea-b77f-2e728ce88125")


def test_download_takes_the_light_scan_and_unpacks_it(museums, tmp_path):
    answer = museum("download", TRICERATOPS, "-o", str(tmp_path / "prints"))
    folder = tmp_path / "prints" / "Triceratops-150k-obj"
    assert answer["saved"] == [str(folder / "thing.mtl"), str(folder / "thing.obj")]
    assert [one.name for one in folder.parent.iterdir()] == ["Triceratops-150k-obj"]
    assert "co octoprint" in answer["note"]


def test_an_stl_that_was_never_made_points_to_the_obj(museums, tmp_path):
    said = failure("download", TRICERATOPS, "--format", "stl", "-o", str(tmp_path))
    assert said.endswith(f"Next: co museum download {TRICERATOPS} --format obj")
    assert list(tmp_path.iterdir()) == []


def test_an_object_in_parts_names_them_and_one_can_be_picked(museums, tmp_path):
    said = failure("download", DEER, "-o", str(tmp_path))
    assert "Deer_mandible.zip" in said and "Deer_skull.zip" in said
    museum("download", DEER, "--file", "Deer_skull.zip", "-o", str(tmp_path))
    assert museums.calls[-1][0].endswith("/Deer_skull.zip")


def test_a_painting_that_is_not_open_is_refused_with_its_page(museums, tmp_path):
    said = failure("download", "480725", "-o", str(tmp_path))
    assert "no open picture of Large Sunflowers" in said and NOLDE["objectURL"] in said


def test_a_picture_is_saved_as_it_is(museums, tmp_path):
    museums.file = b"a picture"
    assert museum("download", "436524", "-o", str(tmp_path))["saved"] == [str(tmp_path / "DP-41223-001.jpg")]
    assert (tmp_path / "DP-41223-001.jpg").read_bytes() == b"a picture"


def test_what_is_already_there_is_kept(museums, tmp_path):
    (tmp_path / "DP-41223-001.jpg").write_text("mine")
    assert "already there" in failure("download", "436524", "-o", str(tmp_path))
    assert (tmp_path / "DP-41223-001.jpg").read_text() == "mine"


def test_a_file_on_another_site_is_not_fetched(museums, tmp_path):
    museums.paintings["436524"] = {**VAN_GOGH, "primaryImage": "https://example.com/picture.jpg"}
    assert "another site" in failure("download", "436524", "-o", str(tmp_path))
    assert not any(urlparse(url).hostname == "example.com" for url, _ in museums.calls)


def test_a_download_that_breaks_off_leaves_nothing(museums, tmp_path, monkeypatch):
    def broken(*args, **kwargs):
        raise httpx.ReadError("gone")

    monkeypatch.setattr(httpx, "stream", broken)
    assert "broke off" in failure("download", "436524", "-o", str(tmp_path))
    assert list(tmp_path.iterdir()) == []


def test_a_museum_that_does_not_answer_is_named(museums):
    museums.down = httpx.ConnectError("no route")
    assert "The Smithsonian did not answer" in failure("search", "vase")
