"""`co photobook` (#4400): pictures drawn here, real PDFs."""

import json
import random

import pytest
from PIL import Image, ImageCms, ImageDraw, ImageFilter
from pypdf import PdfReader
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api
from connectonion.cli.commands.experiments.photobook import _look, _open
from connectonion.cli.main import app

runner = CliRunner()


def scene(seed: int, size=(1600, 1200)) -> Image.Image:
    """A picture with edges, different for each seed."""
    draw_from = random.Random(seed)
    photo = Image.new("RGB", size)
    draw = ImageDraw.Draw(photo)
    for _ in range(60):
        x, y = draw_from.randrange(size[0]), draw_from.randrange(size[1])
        draw.rectangle([x, y, x + draw_from.randrange(90, 500), y + draw_from.randrange(90, 500)],
                       fill=tuple(draw_from.randrange(256) for _ in range(3)))
    return photo


def save(photo, path, day=1, minute=0, **more):
    exif = Image.Exif()
    exif[0x0132] = f"2026:04:{day:02} 09:{minute:02}:00"
    photo.save(path, exif=exif, quality=92, **more)


@pytest.fixture
def album(tmp_path, monkeypatch):
    """Six scenes on six days in japan/."""
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / "japan"
    folder.mkdir()
    for day in range(1, 7):
        save(scene(day), folder / f"IMG_{day}.jpg", day=day)
    return folder


def run(*args):
    return runner.invoke(app, ["photobook", *map(str, args)])


def ok(*args):
    result = run(*args)
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def refused(*args) -> str:
    result = run(*args)
    assert isinstance(result.exception, api.ExperimentError), (result.output, result.exception)
    return str(result.exception)


def test_a_blurred_photo_and_a_double_are_left_out_with_the_reason(album):
    save(scene(9).filter(ImageFilter.GaussianBlur(25)), album / "soft.jpg", day=3)
    save(scene(2).crop((8, 8, 1592, 1192)).filter(ImageFilter.GaussianBlur(1)), album / "again.jpg", day=2, minute=1)
    seen = ok("pick", "japan", "--count", 20)
    assert seen["left_out"] == {"soft.jpg": "blurred", "again.jpg": "like IMG_2.jpg"}
    assert seen["chosen"] == 6 and seen["photos"] == 8


def test_fewer_photos_still_reach_from_the_first_day_to_the_last(album, tmp_path):
    seen = ok("pick", "japan", "--count", 3, "--out", "picks")
    days = [int(path.stem[-1]) for path in sorted((tmp_path / "picks").iterdir())]
    assert days[0] in (1, 2) and days[1] in (3, 4) and days[2] in (5, 6)
    assert list(seen["left_out"].values()) == ["enough without it"] * 3
    assert all((tmp_path / name).is_file() for name in seen["look_at"])


def test_the_photos_themselves_stay_as_they_were(album):
    before = {path.name: path.read_bytes() for path in album.iterdir()}
    ok("pick", "japan")
    assert {path.name: path.read_bytes() for path in album.iterdir()} == before


def test_small_broken_and_heic_files_are_named(album):
    scene(8, (640, 480)).save(album / "small.png")
    (album / "broken.jpg").write_bytes((album / "IMG_1.jpg").read_bytes()[:900])
    (album / "phone.HEIC").write_bytes(b"x")
    seen = ok("pick", "japan")
    assert seen["left_out"]["small.png"] == "too small to print"
    assert sorted(seen["not_readable"]) == ["broken.jpg", "phone.HEIC"]


def test_pick_never_mixes_into_a_folder_that_holds_something(album):
    assert "already holds something" in refused("pick", "japan", "--out", "japan")
    assert "no folder" in refused("pick", "korea")


@pytest.mark.parametrize("photos, pages", [(6, 8), (5, 8)])
def test_the_book_has_an_even_number_of_pages_of_the_right_size(album, photos, pages):
    if photos == 5:
        (album / "IMG_6.jpg").unlink()
    seen = ok("layout", "japan", "--title", "Japan", "--size", "a4-landscape")
    book = PdfReader("book.pdf")
    assert seen["pages"] == len(book.pages) == pages
    size = book.pages[0].mediabox
    assert (round(float(size.width) / 72 * 25.4), round(float(size.height) / 72 * 25.4)) == (297, 210)
    assert book.metadata.title == "Japan"


def test_a_book_too_thin_to_bind_says_so(album):
    seen = ok("layout", "japan", "--title", "Japan")
    assert seen["fits"] == [] and "20 to 300" in seen["note"]


def test_photos_are_shown_whole_inside_a_white_edge(album):
    for path in album.iterdir():
        path.unlink()
    save(Image.new("RGB", (1800, 900), "red"), album / "wide.jpg")
    ok("layout", "japan", "--title", "Japan")
    page = PdfReader("book.pdf").pages[1].images[0].image.convert("RGB")
    left, top, right, bottom = page.split()[1].point(lambda value: 255 if value < 100 else 0).getbbox()
    assert left >= 118 and page.width - right >= 118  # 10 mm at 300 dpi
    assert (right - left) / (bottom - top) == pytest.approx(2, abs=0.02)


def test_pages_follow_the_day_a_photo_was_taken_and_the_cover_can_be_chosen(album):
    for path in album.iterdir():
        path.unlink()
    save(Image.new("RGB", (1500, 1500), "blue"), album / "a.jpg", day=9)
    save(Image.new("RGB", (1500, 1500), "red"), album / "z.jpg", day=1)
    ok("layout", "japan", "--title", "Japan", "--cover", "a.jpg")
    middle = [page.images[0].image.convert("RGB").resize((3, 3)).getpixel((1, 1)) for page in PdfReader("book.pdf").pages[:3]]
    assert [colour.index(max(colour)) for colour in middle] == [2, 0, 2]
    assert "--cover b.jpg is not in" in refused("layout", "japan", "--title", "Japan", "--cover", "b.jpg")


def test_a_photo_that_is_coarse_on_its_page_is_named(album):
    scene(8, (700, 500)).save(album / "small.png")
    assert list(ok("layout", "japan", "--title", "Japan")["coarse"]) == ["small.png"]


def test_text_the_font_cannot_print_is_refused(album, tmp_path):
    assert "empty box" in refused("layout", "japan", "--title", "日本")
    (tmp_path / "no.ttf").write_text("x", encoding="utf-8")
    assert "no font file" in refused("layout", "japan", "--title", "Japan", "--font", "no.ttf")
    assert "too long" in refused("layout", "japan", "--title", "Japan " * 20)


@pytest.mark.parametrize("text, says", [('{"gone.jpg": "x"}', "gone.jpg"), ('["x"]', "JSON object"), ("{", "not valid JSON")])
def test_captions_must_belong_to_photos(album, tmp_path, text, says):
    (tmp_path / "captions.json").write_text(text, encoding="utf-8")
    assert says in refused("layout", "japan", "--title", "Japan", "--captions", "captions.json")


def test_a_wrong_size_or_empty_folder_is_refused(album, tmp_path):
    assert "--size must be one of" in refused("layout", "japan", "--title", "Japan", "--size", "a3")
    (tmp_path / "empty").mkdir()
    assert "co photobook pick" in refused("layout", "empty", "--title", "Japan")


def test_a_profile_is_turned_into_the_colours_that_printers_expect(tmp_path):
    lab = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    Image.new("RGB", (50, 50), (200, 30, 30)).save(tmp_path / "x.png", icc_profile=lab)
    assert _open(tmp_path / "x.png").getpixel((9, 9))[0] == pytest.approx(200, abs=3)


def test_a_plain_picture_is_not_sharp_because_of_its_edge(tmp_path):
    Image.new("RGB", (1600, 1200), "red").save(tmp_path / "red.jpg")
    assert _look(tmp_path / "red.jpg")["sharp"] < 0.5
