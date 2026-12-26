"""Museums (#4329): open 3D models from the Smithsonian and open pictures from The Met. Neither needs a key."""

import re
import zipfile
from pathlib import Path
from typing import Optional
from urllib.parse import unquote, urlparse

import httpx
import typer

from .api import ExperimentError, emit, group, request

museum_app = group(
    "museum",
    "Museums: find an object and download its open 3D model (Smithsonian) or picture (The Met).",
    "no key and no sign-in. The files are CC0, free for any use; naming the museum is good manners. CC0 settles "
    "copyright, not respect: read the object's page before printing human remains or something sacred",
    'search "mantis shrimp" --3d',
    writes="Changes nothing at the museums; download saves files on this computer and never replaces one.",
)

SMITHSONIAN = "https://3d-api.si.edu"
MET = "https://collectionapi.metmuseum.org/public/collection"
FILE_HOSTS = ("3d-api.si.edu", "images.metmuseum.org")
PAGE = 100  # files asked for in one search; an object has several
OBJECT = typer.Argument(..., help="ID from co museum search: a number is The Met, a long code the Smithsonian")
PRINTABLE = ("stl", "obj", "ply")  # best first; many objects have only one of these
PRINTING = ("Open it in your slicer and check its size there, since the file does not say its unit. An OBJ is a raw "
            "scan and may need the slicer's repair; a PLY may first need converting to STL, which Blender and MeshLab "
            "do. Send the sliced file on with co octoprint upload.")


def _ask(museum: str, url: str, **params):
    """One read, with a failure that names the museum."""
    try:
        return request(url, params=params)
    except ExperimentError as error:
        if error.status == 404:
            raise
        raise ExperimentError(f"{museum} answered HTTP {error.status}. Next: wait a minute and run it again",
                              status=error.status) from None
    except (httpx.HTTPError, ValueError) as error:
        raise ExperimentError(f"{museum} did not answer properly ({type(error).__name__}). Next: check the internet "
                              "connection and run it again") from None


def _files(**params) -> tuple:
    """(the Smithsonian's downloadable files, whether it has more). It also lists previews, which are left out."""
    found = _ask("The Smithsonian", f"{SMITHSONIAN}/api/v1.0/content/file/search", rows=PAGE, **params)
    files = [{"object": row["content"]["model_url"].removeprefix("3d_package:"), "title": row.get("title"),
              "file": unquote(row["content"]["uri"].rsplit("/", 1)[-1]), "format": row["content"].get("model_type"),
              "quality": row["content"].get("quality"), "bytes": row["content"].get("file_size"),
              "url": row["content"]["uri"]}
             for row in found["rows"] if row["content"].get("usage") == "Download3D"]
    return files, found["rowCount"] > len(found["rows"])


def _models(files: list) -> list:
    """The files grouped by object, in the order they came."""
    models = {}
    for one in files:
        model = models.setdefault(one["object"], {
            "id": one["object"], "title": one["title"] or None, "museum": "Smithsonian", "kind": "3D model",
            "open": True, "licence": "CC0", "link": f"{SMITHSONIAN}/voyager/3d_package:{one['object']}", "files": []})
        model["files"].append({name: one[name] for name in ("file", "format", "quality", "bytes", "url")})
    return list(models.values())


def _artwork(number: int) -> dict:
    """One object of The Met. Only public domain works come with a picture."""
    found = _ask("The Met", f"{MET}/v1/objects/{number}")
    is_open = bool(found["isPublicDomain"] and found["primaryImage"])
    pictures = [found["primaryImage"], *(found.get("additionalImages") or [])] if is_open else []
    return {
        "id": str(number), "title": found["title"], "maker": found["artistDisplayName"] or found["culture"] or None,
        "date": found["objectDate"] or None, "medium": found["medium"] or None, "museum": "The Met", "kind": "picture",
        "open": is_open,
        "licence": "CC0" if is_open else found["rightsAndReproduction"] or "no open picture: The Met has not released one",
        "credit": found["creditLine"] or None, "link": found["objectURL"],
        "files": [{"file": url.rsplit("/", 1)[-1], "format": "jpg", "url": url} for url in pictures],
    }


def _listed(number: int) -> Optional[dict]:
    """A search result, or None when the search still lists an object that the collection no longer has."""
    try:
        return _artwork(number)
    except ExperimentError as error:
        if error.status != 404:
            raise
        return None


def _object(identifier: str) -> dict:
    code = identifier.removeprefix("3d_package:").lower()
    if code.isdecimal():
        try:
            return _artwork(int(code))
        except ExperimentError as error:
            if error.status != 404:
                raise
            raise ExperimentError(f"The Met has no object {code}. Next: co museum search \"...\"") from None
    if not re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", code):
        raise ExperimentError(f"{identifier} is not an object ID. Next: co museum search \"...\"")
    models = _models(_files(model_url=f"3d_package:{code}")[0])
    if not models:
        raise ExperimentError(f"The Smithsonian has no 3D files to download for {code}. Next: co museum search \"...\" --3d")
    return models[0]


@museum_app.command("search", epilog='Example: co museum search "mantis shrimp" --3d  |  co museum search sunflowers --from met')
def search(
    words: str = typer.Argument(..., help="What to look for. Animals and fossils are filed under their scientific name, such as triceratops"),
    models: bool = typer.Option(False, "--3d", help="Only 3D models, which is the Smithsonian"),
    source: Optional[str] = typer.Option(None, "--from", help="Only one museum: smithsonian or met"),
    limit: int = typer.Option(5, "--limit", "-n", min=1, max=50, help="How many objects from each museum"),
):
    """Find objects: 3D models at the Smithsonian and pictures at The Met. The formats show what each has; stl was made for printing and comes first. Read-only."""
    if source not in (None, "smithsonian", "met"):
        raise ExperimentError(f"--from {source} is not one of: smithsonian, met. Next: co museum search --help")
    if models and source == "met":
        raise ExperimentError("The Met has pictures and no 3D models. Next: leave out --3d, or --from met")
    objects, more = [], False
    if source != "met":
        answers = [_files(q=words, model_type=kind) for kind in PRINTABLE]
        found = _models([one for files, _ in answers for one in files])
        more = len(found) > limit or any(unread for _, unread in answers)
        objects += found[:limit]
    if source != "smithsonian" and not models:
        found = _ask("The Met", f"{MET}/v1.1/search", hasImages="true", q=words, limit=limit)
        objects += [one for one in map(_listed, found["objectIDs"] or []) if one]  # null when nothing matches
        more = more or found["total"] > limit
    for one in objects:
        one["formats"] = sorted({file["format"] for file in one.pop("files")}, reverse=True)
    emit({"objects": objects, "more": more})


@museum_app.command("show", epilog="Example: co museum show d8c623be-4ebc-11ea-b77f-2e728ce88125")
def show(identifier: str = OBJECT):
    """Read one object: its title, licence, link and the files it offers. Read-only."""
    emit(_object(identifier))


def _choose(model: dict, wanted: Optional[str], name: Optional[str]) -> dict:
    """The one file to fetch. A full resolution scan can be a gigabyte, so it is taken only when nothing else fits."""
    files, again = model["files"], f"co museum download {model['id']}"
    if name:
        named = next((one for one in files if one["file"] == name), None)
        if not named:
            raise ExperimentError(f"It has no file {name}. Next: co museum show {model['id']}")
        return named
    has = {one["format"] for one in files}
    best = next((kind for kind in PRINTABLE if kind in has), sorted(has)[0])
    wanted = wanted or best
    fitting = [one for one in files if one["format"] == wanted]
    if not fitting:
        other = "Slicers open an OBJ too. " if best == "obj" else ""
        raise ExperimentError(f"It has no {wanted} file, only {', '.join(sorted(has))}. {other}"
                              f"Next: {again} --format {best}")
    light = [one for one in fitting if (one["quality"] or "").lower() != "full_resolution"] or fitting
    if len(light) > 1:
        raise ExperimentError(f"It has {len(light)} {wanted} files: {', '.join(one['file'] for one in light)}. "
                              f"Next: {again} --file {light[0]['file']}")
    return light[0]


def _save(url: str, folder: Path) -> Path:
    """Stream one file into the folder. A download that breaks off leaves nothing behind."""
    if urlparse(url).hostname not in FILE_HOSTS or not url.startswith("https://"):
        raise ExperimentError("The museum's answer points to a file on another site, so nothing was downloaded.")
    path = folder / Path(unquote(urlparse(url).path)).name
    there = next((one for one in (path, path.with_suffix("")) if one.exists()), None)
    if there:
        raise ExperimentError(f"{there} is already there. Next: use it, or add --output <another folder>")
    folder.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    try:
        with httpx.stream("GET", url, timeout=60, follow_redirects=False) as answer, part.open("wb") as handle:
            answer.raise_for_status()
            for chunk in answer.iter_bytes():
                handle.write(chunk)
        part.rename(path)
    except httpx.HTTPError as error:
        raise ExperimentError(f"The download broke off ({type(error).__name__}) and nothing was kept. "
                              "Next: run it again") from None
    finally:
        part.unlink(missing_ok=True)
    return path


def _unpack(archive: Path) -> list:
    """Models come zipped with their textures. Unpack into a folder of the same name and drop the zip."""
    folder = archive.with_suffix("")
    try:
        with zipfile.ZipFile(archive) as packed:
            packed.extractall(folder)
    except zipfile.BadZipFile:
        raise ExperimentError(f"{archive.name} is not a readable zip file. Next: delete it and run it again") from None
    archive.unlink()
    return sorted(path for path in folder.rglob("*") if path.is_file())


@museum_app.command("download", epilog="Example: co museum download d8c623be-4ebc-11ea-b77f-2e728ce88125 --format obj  |  co museum download 436524")
def download(
    identifier: str = OBJECT,
    wanted: Optional[str] = typer.Option(None, "--format", help="3D models: stl, obj, ply, glb, gltf or usdz. Left out: the first of stl, obj, ply that it has"),
    name: Optional[str] = typer.Option(None, "--file", help="One exact file named by co museum show"),
    output: Path = typer.Option(Path("."), "--output", "-o", help="Folder to save in"),
):
    """Download an object's 3D model or picture. Writes it to a folder on this computer, unpacked. Refuses an object without an open file, and never replaces what is there."""
    found = _object(identifier)
    if found["kind"] == "picture":
        if wanted or name:
            raise ExperimentError(f"The Met has pictures and no 3D models. Next: co museum download {found['id']}")
        if not found["open"]:
            raise ExperimentError(f"The Met has no open picture of {found['title']}, so nothing was downloaded. "
                                  f"Next: see it at {found['link']}")
    chosen = found["files"][0] if found["kind"] == "picture" else _choose(found, wanted, name)
    path = _save(chosen["url"], output.expanduser())
    saved = _unpack(path) if path.suffix.lower() == ".zip" else [path]
    answer = {"title": found["title"], "museum": found["museum"], "licence": found["licence"], "link": found["link"],
              "saved": [str(one) for one in saved]}
    emit({**answer, "note": PRINTING} if found["kind"] == "3D model" else answer)
