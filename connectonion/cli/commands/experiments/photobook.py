"""From a folder of photos to a print-ready book (#4400), on this computer only. The file follows Prodigi's guide: single
pages at 300 dpi without bleed, front cover first, back cover last, an even number, 10 mm free at every edge."""

import io
import shutil
from datetime import datetime
from pathlib import Path
from statistics import median
from typing import Optional

import typer

from .api import ExperimentError, emit, group, json_file

photobook_app = group(
    "photobook",
    "Photo book: choose the best of many photos and lay them out as a PDF for a printer.",
    "nothing to sign in to; photos stay on this computer",
    "pick ./japan --count 40 --out picks",
    writes="Creates new files and never changes a photo.",
)

KINDS = {".jpg", ".jpeg", ".png", ".webp"}
SIZES = {"square": (210, 210), "a4": (210, 297), "a4-landscape": (297, 210), "a5": (148, 210),
         "a5-landscape": (210, 148)}
BINDINGS = {"softcover": (20, 300), "hardcover": (24, 300)}
DPI, MARGIN_MM, CAPTION_MM = 300, 12, 10
SAME = 6  # of 64: how many differences two pictures may have and still be the same scene
BLURRED = 0.3  # sharpness below this share of the folder's middle value
SMALLEST = 1000  # pixels on the long side; less prints coarse on a whole page


def _mm(length: float) -> int:
    return round(length / 25.4 * DPI)


def _open(path: Path):
    """The photo upright, in sRGB: a phone's wider colours would print pale without the conversion."""
    from PIL import Image, ImageCms, ImageOps

    try:
        photo = ImageOps.exif_transpose(Image.open(path))
        profile = photo.info.get("icc_profile")
        if profile and photo.mode == "RGB":
            photo = ImageCms.profileToProfile(photo, ImageCms.ImageCmsProfile(io.BytesIO(profile)),
                                              ImageCms.createProfile("sRGB"))
        return photo.convert("RGB")
    except (OSError, ValueError, SyntaxError, ImageCms.PyCMSError, Image.DecompressionBombError):
        raise ExperimentError(f"{path} cannot be read as a photo. Next: export it again, or take it out")


def _taken(path: Path) -> datetime:
    """When the camera says, or else the file's own date."""
    from PIL import Image

    try:
        with Image.open(path) as photo:
            exif = photo.getexif()
        written = exif.get_ifd(0x8769).get(0x9003) or exif.get(0x0132)  # DateTimeOriginal, DateTime
        return datetime.strptime(str(written).strip("\0 "), "%Y:%m:%d %H:%M:%S")
    except (OSError, ValueError, SyntaxError):
        return datetime.fromtimestamp(path.stat().st_mtime)


def _look(path: Path) -> dict:
    """What pick compares: the date, how sharp, and a 64-bit fingerprint of light and dark."""
    from PIL import ImageFilter, ImageStat

    photo = _open(path)
    pixels = max(photo.size)
    grey = photo.convert("L")
    grey.thumbnail((800, 800))
    edges = grey.filter(ImageFilter.Kernel((3, 3), (0, 1, 0, 1, -4, 1, 0, 1, 0), scale=1, offset=128))
    edges = edges.crop((1, 1, edges.width - 1, edges.height - 1))  # Pillow leaves the outermost pixels as they were
    dots = grey.resize((9, 8)).tobytes()
    bits = "".join("1" if dots[row * 9 + n] > dots[row * 9 + n + 1] else "0" for row in range(8) for n in range(8))
    photo.thumbnail((300, 300))
    return {"path": path, "taken": _taken(path), "sharp": ImageStat.Stat(edges).stddev[0], "bits": int(bits, 2),
            "pixels": pixels, "small": photo}


def _photos(folder: Path) -> tuple:
    """(photos looked at, in order of time; names of files left out because they cannot be read)."""
    if not folder.is_dir():
        raise ExperimentError(f"{folder} is no folder. Next: check the path")
    files = [path for path in sorted(folder.rglob("*")) if path.is_file() and not path.name.startswith(".")]
    looks, unread = [], [str(path.relative_to(folder)) for path in files if path.suffix.lower() in (".heic", ".heif")]
    for path in files:
        if path.suffix.lower() in KINDS:
            try:
                looks.append(_look(path))
            except ExperimentError:
                unread.append(str(path.relative_to(folder)))
    if not looks:
        raise ExperimentError(f"No JPG or PNG photo in {folder}. Next: export the photos as JPG first")
    return sorted(looks, key=lambda look: (look["taken"], look["path"].name)), unread


def _choose(looks: list, count: int) -> tuple:
    """(chosen, left out with a reason). Blurred, tiny and double ones go; then each stretch of time gives its sharpest."""
    limit = BLURRED * median(look["sharp"] for look in looks)
    left = [(look, "blurred" if look["sharp"] < limit else "too small to print") for look in looks
            if look["sharp"] < limit or look["pixels"] < SMALLEST]
    dropped, kept = [look for look, _ in left], []
    for look in sorted((look for look in looks if look not in dropped), key=lambda look: -look["sharp"]):
        twin = next((one for one in kept if (one["bits"] ^ look["bits"]).bit_count() <= SAME), None)
        left.append((look, f"like {twin['path'].name}")) if twin else kept.append(look)
    kept.sort(key=lambda look: (look["taken"], look["path"].name))
    if len(kept) <= count:
        return kept, left
    chosen = [max(kept[n * len(kept) // count:(n + 1) * len(kept) // count], key=lambda look: look["sharp"])
              for n in range(count)]
    return chosen, left + [(look, "enough without it") for look in kept if look not in chosen]


def _sheet(looks: list, out: Path) -> Path:
    """All pictures small on one, each with its file name, for somebody to look at."""
    from PIL import Image, ImageDraw

    sheet = Image.new("RGB", (8 * 210, (len(looks) + 7) // 8 * 225), "white")
    draw = ImageDraw.Draw(sheet)
    for n, look in enumerate(looks):
        small = look["small"].copy()
        small.thumbnail((200, 200))
        sheet.paste(small, (n % 8 * 210 + 5, n // 8 * 225 + 5))
        name = look["name"].encode("ascii", "replace").decode()[:32]
        draw.text((n % 8 * 210 + 5, n // 8 * 225 + 208), name, fill="black")
    sheet.save(out, quality=85)
    return out


@photobook_app.command("pick", epilog="Example: co photobook pick ./japan --count 40 --out picks")
def pick(
    folder: Path = typer.Argument(..., help="Folder with the photos, subfolders included"),
    count: int = typer.Option(40, min=1, max=298, help="How many photos the book should have"),
    out: Path = typer.Option(Path("picks"), help="New folder for copies of the chosen photos"),
):
    """Creates a folder of suggested photos, without blurred ones and doubles. Look at both overview pictures, then change it."""
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise ExperimentError(f"{out} already holds something. Next: give another --out")
    looks, unread = _photos(folder)
    chosen, left = _choose(looks, count)
    out.mkdir(parents=True, exist_ok=True)
    for number, look in enumerate(chosen, 1):
        look["name"] = f"{number:03}-{look['path'].name}"
        shutil.copy2(look["path"], out / look["name"])
    for look, _ in left:
        look["name"] = look["path"].name
    sheets = [_sheet(chosen, out.with_name(out.name + "-chosen.jpg"))]
    if left:
        sheets.append(_sheet([look for look, _ in left], out.with_name(out.name + "-left-out.jpg")))
    emit({"photos": len(looks), "chosen": len(chosen), "folder": str(out), "look_at": [str(one) for one in sheets],
          "left_out": {str(look["path"].relative_to(folder)): why for look, why in left}, "not_readable": unread,
          "next": f"co photobook layout {out} --title <title> --out book.pdf"})


def _font(text: str, points: float, path: Optional[Path]):
    """A font that has every character of the text. Pillow's own knows Latin letters only."""
    from PIL import ImageFont

    try:
        font = ImageFont.truetype(str(path), points / 72 * DPI) if path else ImageFont.load_default(points / 72 * DPI)
    except OSError:
        raise ExperimentError(f"--font {path} is no font file that can be read. Next: give a .ttf, .otf or .ttc file")
    box = bytes(font.getmask("\U0010ffff"))  # what the font draws for a character it does not have
    if strange := [one for one in text if not one.isspace() and bytes(font.getmask(one)) == box]:
        raise ExperimentError(f"The font has no {strange[0]!r}, so it would print as an empty box. Next: --font with a "
                              "font file that has it")
    return font


def _write(page, text: str, middle: int, points: float, font: Optional[Path]) -> None:
    from PIL import ImageDraw

    draw, letters = ImageDraw.Draw(page), _font(text, points, font)
    if draw.textlength(text, letters) > page.width - 2 * _mm(MARGIN_MM):
        raise ExperimentError(f"This text is too long for one line: {text}. Next: shorten it")
    draw.text((page.width // 2, middle), text, font=letters, fill=(40, 40, 40), anchor="mm")


def _photo_page(path: Path, size: tuple, text: str, points: float, font: Optional[Path]) -> tuple:
    """(page, dots per inch the photo has there). The whole photo is shown; nothing of it is cut off."""
    from PIL import Image

    page, photo = Image.new("RGB", (_mm(size[0]), _mm(size[1])), "white"), _open(path)
    edge, below = _mm(MARGIN_MM), _mm(CAPTION_MM * points / 11) if text else 0
    room = (page.width - 2 * edge, page.height - 2 * edge - below)
    scale = min(room[0] / photo.width, room[1] / photo.height)
    photo = photo.resize((round(photo.width * scale), round(photo.height * scale)), Image.Resampling.LANCZOS)
    top = edge + (room[1] - photo.height) // 2
    page.paste(photo, ((page.width - photo.width) // 2, top))
    if text:
        _write(page, text, top + photo.height + below * 2 // 3, points, font)
    return page, round(DPI / scale)


def _captions(path: Optional[Path], names: list) -> dict:
    captions = json_file(str(path)) if path else {}
    if not isinstance(captions, dict) or not all(isinstance(text, str) for text in captions.values()):
        raise ExperimentError('--captions must be a JSON object such as {"001-IMG_2041.jpg": "The first morning"}')
    if strange := sorted(set(captions) - set(names)):
        raise ExperimentError(f"--captions names photos that are not in the folder: {', '.join(strange)}")
    return captions


@photobook_app.command("layout", epilog='Example: co photobook layout picks --title "Japan 2026" --out book.pdf')
def layout(
    folder: Path = typer.Argument(..., help="Folder with the chosen photos; they go in by the date they were taken"),
    title: str = typer.Option(..., help="Text on the front cover"),
    cover: Optional[str] = typer.Option(None, help="File name of the photo on the cover; by default the first one"),
    out: Path = typer.Option(Path("book.pdf"), help="The PDF to write; an older one is replaced"),
    size: str = typer.Option("square", help=f"Page size: {', '.join(SIZES)}"),
    captions: Optional[Path] = typer.Option(None, help="JSON file: file name to one line of text under that photo"),
    font: Optional[Path] = typer.Option(None, help="Font file, needed for text that is not in Latin letters"),
):
    """Creates the print PDF: cover with title, one whole photo on each page, back cover. Look at every page before you order."""
    from PIL import Image
    from pypdf import PdfWriter

    if size not in SIZES or out.suffix.lower() != ".pdf":
        raise ExperimentError(f"--size must be one of {', '.join(SIZES)}, and --out must end in .pdf")
    if not folder.is_dir() or not (files := [one for one in folder.iterdir() if one.suffix.lower() in KINDS]):
        raise ExperimentError(f"No JPG or PNG photo in {folder}. Next: co photobook pick <folder> --out {folder}")
    files.sort(key=lambda path: (_taken(path), path.name))
    front = next((one for one in files if one.name == cover), None if cover else files[0])
    if not front:
        raise ExperimentError(f"--cover {cover} is not in {folder}. Next: give a file name from that folder")
    texts, book, coarse = _captions(captions, [path.name for path in files]), PdfWriter(), {}

    def add(page) -> None:
        sheet = io.BytesIO()
        page.save(sheet, "PDF", resolution=DPI, quality=92)
        book.append(sheet)

    add(_photo_page(front, SIZES[size], title, 28, font)[0])
    for path in files:
        page, dots = _photo_page(path, SIZES[size], texts.get(path.name, ""), 11, font)
        add(page)
        if dots < 150:
            coarse[path.name] = f"{dots} dots per inch"
    white = Image.new("RGB", (_mm(SIZES[size][0]), _mm(SIZES[size][1])), "white")
    for _ in range(1 + len(files) % 2):  # the back cover, and one more when the count would be odd
        add(white)
    book.add_metadata({"/Title": title})
    book.write(out)
    pages = len(book.pages)
    fits = [name for name, (least, most) in BINDINGS.items() if least <= pages <= most]
    emit({"file": str(out), "pages": pages, "size_mm": list(SIZES[size]), "fits": fits, "coarse": coarse,
          "note": "Look at every page: a printed book is not taken back for a typing mistake." if fits else
          "Printers bind 20 to 300 pages. Next: change the number of photos"})
