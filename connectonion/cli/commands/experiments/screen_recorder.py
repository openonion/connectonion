"""The process that stays behind `co screen record`: it holds one screencapture and always ends it.

Run by screen.py as `python -I screen_recorder.py <descriptor of the locked state file> <job as JSON>`, so only the
standard library is here. What it learned on macOS 15 and 26:
- screencapture -V <seconds> loses the whole video when it is interrupted, so the time is kept here instead.
- Without -V, SIGINT ends and saves the video on both. On 15 a closed stdin also ends it, so stdin stays open.
- It writes QuickTime whatever the file is called, so an .mp4 goes through avconvert, which copies the video as it is.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

STARTING = 1.0  # a refused screencapture exits well within this


def main(descriptor: int, job: dict) -> None:
    stopping = []
    signal.signal(signal.SIGTERM, lambda *_: stopping.append(True))
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    raw, output = Path(job["raw"]), Path(job["output"])
    with os.fdopen(descriptor, "r+", encoding="utf-8") as state:

        def say(**words):
            state.seek(0)
            state.truncate()
            state.write(json.dumps({**words, "pid": os.getpid(), "raw": str(raw), "output": str(output)}))
            state.flush()

        say(status="starting")
        try:
            say(status="saved", ended=datetime.now().astimezone().isoformat(timespec="seconds"),
                **_record(job, raw, output, stopping, say), **({"note": job["note"]} if job["note"] else {}))
            shutil.rmtree(raw.parent, ignore_errors=True)
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            left = f". What was recorded is at {raw}" if raw.exists() else ""
            say(status="failed", reason=f"{error}{left}")


def _record(job: dict, raw: Path, output: Path, stopping: list, say) -> dict:
    with open(raw.with_suffix(".log"), "w+", encoding="utf-8") as log:
        capture = subprocess.Popen(["screencapture", "-x", "-v", *job["options"], str(raw)],
                                   stdin=subprocess.PIPE, stdout=log, stderr=log)
        began = time.monotonic()
        while capture.poll() is None and time.monotonic() - began < STARTING:
            time.sleep(0.05)
        if capture.poll() is None:
            say(status="recording")
        while capture.poll() is None and not stopping and time.monotonic() - began < job["limit"] + STARTING / 2:
            time.sleep(0.05)
        seconds = time.monotonic() - began
        if capture.poll() is None:
            capture.send_signal(signal.SIGINT)
            capture.wait(60)
        log.seek(0)
        said = " ".join(log.read().split())
    if not raw.exists():
        raise RuntimeError(f"macOS recorded nothing ({said or 'it gave no reason'})")
    if output.suffix.lower() == ".mp4":
        subprocess.run(["avconvert", "--preset", "PresetPassthrough", "--source", str(raw), "--output", str(output)],
                       check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        shutil.move(raw, output)
    return {"saved": str(output), "seconds": round(seconds, 1), "bytes": output.stat().st_size}


if __name__ == "__main__":
    main(int(sys.argv[1]), json.loads(sys.argv[2]))
