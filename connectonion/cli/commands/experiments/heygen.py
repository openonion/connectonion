"""co heygen (#4286): a presenter from HeyGen speaks your script, through HeyGen's own command line program."""

import hashlib
import json
import re
import shlex
import shutil
import subprocess
import time
from pathlib import Path
from typing import Optional

import typer

from .api import ExperimentError, emit, group, mutation, text_file

INSTALL = "curl -fsSL https://static.heygen.ai/cli/install.sh | bash"
AI_MADE = "The presenter and the voice are AI-made. Say so wherever the video is published."
NOTE = (f"This uses paid credit, and HeyGen does not say beforehand how much; the length of the video decides it. {AI_MADE} "
        "The same command within 24 hours gives the same video again and is not paid for twice.")

heygen_app = group(
    "heygen",
    "a presenter speaks your script in a video.",
    f"install HeyGen's own program with {INSTALL} (macOS, Linux, or WSL on Windows), then heygen auth login",
    "presenters  |  co heygen video <presenter-id> --input-file script.txt --output intro.mp4",
    writes="Makes a video and uses paid credit only with --yes.",
)
OUTPUT = typer.Option(..., "--output", "-o", help="New .mp4 file")
MINUTES = typer.Option(20, "--minutes", min=1, max=120, help="Wait this long for the video")


def heygen(*words: str, body: dict = None) -> dict:
    """Run HeyGen's program, which prints JSON, and return its answer."""
    program = shutil.which("heygen")
    if not program:
        raise ExperimentError(f"HeyGen's program is not on this computer. Next: {INSTALL}")
    ran = subprocess.run([program, *words, *(["--data", "-"] if body else [])], input=json.dumps(body) if body else "",
                         capture_output=True, text=True, encoding="utf-8")
    if ran.returncode == 0:
        return json.loads(ran.stdout)
    if ran.returncode == 3:
        raise ExperimentError("HeyGen did not accept the sign-in, or your plan does not allow this. Next: heygen auth status")
    try:
        reason = json.loads(ran.stderr)["error"]["message"]
    except (ValueError, KeyError, TypeError):
        reason = (ran.stderr.strip().splitlines() or ["it gave no reason"])[-1]
    raise ExperimentError(f"HeyGen refused: {str(reason)[:300]}. Next: co heygen --help")


def _left() -> dict:
    """What the account has left. HeyGen fills in one of three kinds of billing."""
    account = heygen("user", "me", "get")["data"]
    kind = account.get("billing_type")
    # Do not let a remote field select an arbitrary object for the preview.
    for plan in ("wallet", "credit", "credits", "subscription", "api", "unlimited"):
        if kind == plan:
            details = account.get(plan)
            if not isinstance(details, dict):
                return {"billing": plan, "left": None}
            fields = ("remaining_balance", "remaining_credits", "credits", "balance", "remaining")
            left = {key: details[key] for key in fields if type(details.get(key)) in (int, float)}
            return {"billing": plan, "left": left or None}
    return {"billing": None, "left": None}


def _new_file(output: str) -> Path:
    """Checked before anything is paid for."""
    path = Path(output).expanduser().absolute()
    if path.suffix.lower() != ".mp4" or path.exists() or not path.parent.is_dir():
        raise ExperimentError(f"--output {output} must be a new file that ends in .mp4, in a folder that exists. "
                              "Next: choose another name")
    return path


def _length(script: str) -> int:
    """Roughly, in seconds: people say 150 English words or 270 Chinese characters a minute."""
    han = len(re.findall(r"[\u4e00-\u9fff]", script))
    return max(1, round(han / 4.5 + len(re.findall(r"[^\W\u4e00-\u9fff]+", script)) / 2.5))


def _fetch(video: str, path: Path, minutes: float) -> None:
    """Wait for a video that is already paid for, and save it."""
    later = f"co heygen save {video} --output {shlex.quote(str(path))}"
    ends = time.monotonic() + minutes * 60
    while (now := heygen("video", "get", video)["data"])["status"] != "completed":
        if now["status"] == "failed":
            raise ExperimentError(f"HeyGen could not make the video: {now.get('failure_message') or 'it gave no reason'}. "
                                  "For 24 hours the same words give this same answer. Next: change the script")
        if time.monotonic() > ends:
            raise ExperimentError(f"The video is not ready after {minutes:g} minutes. It is paid for and goes on at "
                                  f"HeyGen. Next: {later}")
        time.sleep(10)
    heygen("video", "download", video, "--output-path", str(path))
    emit({"saved": str(path), "video": video, "seconds": now.get("duration"), "page": now.get("video_page_url"),
          "note": AI_MADE})


@heygen_app.command("left", epilog="Example: co heygen left")
def heygen_left():
    """Print what the account has left to spend: a balance or credits. Read-only."""
    emit(_left())


@heygen_app.command("presenters", epilog="Example: co heygen presenters --mine")
def heygen_presenters(
    mine: bool = typer.Option(False, "--mine", help="Only the ones made in your account"),
    limit: int = typer.Option(20, min=1, max=50, help="Page size"),
    page: Optional[str] = typer.Option(None, help="next_page from the answer before"),
):
    """List presenters and their IDs. digital_twin and photo_avatar are made from a real person or a picture. Read-only."""
    found = heygen("avatar", "looks", "list", "--limit", str(limit), "--ownership", "private" if mine else "public",
                   *(["--token", page] if page else []))
    emit({"presenters": [{"id": one["id"], "name": one["name"], "kind": one["avatar_type"],
                          "shape": one.get("preferred_orientation"), "has_voice": bool(one.get("default_voice_id")),
                          "picture": one.get("preview_image_url")} for one in found["data"]],
          "next_page": found.get("next_token")})


@heygen_app.command("voices", epilog="Example: co heygen voices --language Chinese")
def heygen_voices(
    language: Optional[str] = typer.Option(None, help="Such as English or Chinese"),
    limit: int = typer.Option(20, min=1, max=100, help="Page size"),
    page: Optional[str] = typer.Option(None, help="next_page from the answer before"),
):
    """List HeyGen's own voices and their IDs, for a presenter without a voice or for another language. Read-only."""
    found = heygen("voice", "list", "--limit", str(limit), *(["--language", language] if language else []),
                   *(["--token", page] if page else []))
    emit({"voices": [{"id": one["voice_id"], "name": one["name"], "language": one["language"],
                      "sample": one.get("preview_audio_url")} for one in found["data"]],
          "next_page": found.get("next_token")})


@heygen_app.command("video", epilog="Example: co heygen video <presenter-id> --input-file script.txt --output intro.mp4 --yes")
def heygen_video(
    presenter: str = typer.Argument(..., help="Presenter ID from co heygen presenters"),
    input_file: str = typer.Option(..., "--input-file", help="Text file with the words to speak; - reads stdin"),
    output: str = OUTPUT,
    voice: Optional[str] = typer.Option(None, help="Voice ID from co heygen voices; otherwise the presenter's own"),
    shape: str = typer.Option("16:9", help="16:9, 9:16 (phone), 1:1, 4:5 or 5:4"),
    minutes: int = MINUTES,
    yes: bool = typer.Option(False, "--yes", help="Make the video and use credit; otherwise preview"),
):
    """Creates one video of a presenter who speaks a text, and uses paid credit, only with --yes; otherwise previews.

    It prints the video's ID as soon as HeyGen has the order, then waits and saves the file. If that is cut short,
    co heygen save fetches the same video.
    """
    path, script = _new_file(output), text_file(input_file).strip()
    if not script or shape not in ("16:9", "9:16", "1:1", "4:5", "5:4"):
        raise ExperimentError("The script is empty, or --shape is not one of the five. Next: co heygen video --help")
    who = heygen("avatar", "looks", "get", presenter)["data"]
    if not voice and not who.get("default_voice_id"):
        raise ExperimentError(f"{who['name']} has no voice of their own. Next: co heygen voices, then add --voice <id>")
    body = {"type": "avatar", "avatar_id": presenter, "script": script, "aspect_ratio": shape,
            **({"voice_id": voice} if voice else {})}
    if mutation(yes, "Make a video at HeyGen", {**body, "about_seconds": _length(script), "account": _left()},
                {"presenter": who["name"], "kind": who["avatar_type"], "output": str(path)}, NOTE):
        same = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
        video = heygen("video", "create", "--idempotency-key", same, body={**body, "title": path.stem})["data"]["video_id"]
        typer.echo(f"HeyGen is making video {video}. If this ends early: co heygen save {video} --output {shlex.quote(str(path))}", err=True)
        _fetch(video, path, minutes)


@heygen_app.command("save", epilog="Example: co heygen save <video-id> --output intro.mp4")
def heygen_save(video: str = typer.Argument(..., help="Video ID that co heygen video printed"), output: str = OUTPUT,
                minutes: int = MINUTES):
    """Creates a file with a video that was already ordered, waiting until it is ready. Uses no credit."""
    _fetch(video, _new_file(output), minutes)
