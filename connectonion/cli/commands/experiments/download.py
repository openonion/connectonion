"""Save one file that a provider's answer links to."""

import ipaddress
import os
from pathlib import Path
from urllib.parse import urlparse

import httpx

from .api import ExperimentError

MOST = 500 * 1024 * 1024


def _on_the_internet(url: str) -> bool:
    parsed = urlparse(url)
    host = parsed.hostname or ""
    try:
        public = ipaddress.ip_address(host).is_global
    except ValueError:
        public = "." in host and not host.endswith((".local", ".lan", ".home", ".internal", ".home.arpa"))
    return parsed.scheme == "https" and public


def download(url: str, path: Path, maker: str, next_step: str) -> None:
    """Stream the file to path. The link is the whole permission, so no credential goes with it, and no error shows it.

    A download that breaks off leaves nothing behind, and an older file at path stays as it was.
    """
    if not _on_the_internet(url):
        raise ExperimentError(f"{maker} sent a link that is not an https address on the internet, so nothing was "
                              f"downloaded. Next: {next_step}")
    part = path.with_name(path.name + ".part")
    try:
        with httpx.stream("GET", url, timeout=60) as answer, part.open("wb") as file:
            answer.raise_for_status()
            size = 0
            for block in answer.iter_bytes(1 << 20):
                size += len(block)
                if size > MOST:
                    raise ExperimentError(f"{path.name} is over {MOST >> 20} MB, so the download was stopped. "
                                          f"Next: export it in {maker} itself")
                file.write(block)
        os.replace(part, path)
    except httpx.HTTPStatusError as error:
        raise ExperimentError(f"{maker} made {path.name}, but its link answered HTTP {error.response.status_code}, so "
                              f"nothing was saved. Next: {next_step}") from None
    except httpx.HTTPError as error:
        raise ExperimentError(f"The download of {path.name} broke off ({type(error).__name__}), so nothing was saved. "
                              f"Next: {next_step}") from None
    finally:
        part.unlink(missing_ok=True)
