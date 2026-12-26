"""Saved articles as one book on a Kindle (#4367): build the EPUB here, send it with the user's own mail account."""

import re
import zipfile
from pathlib import Path
from typing import List, Optional

import typer

from .api import ExperimentError, emit, group, key, mutation

kindle_app = group(
    "kindle",
    "Kindle: make one book from articles you saved, and mail it to your own Kindle.",
    "make needs nothing. For send: co auth google or co auth microsoft, co env set KINDLE_EMAIL <name>@kindle.com, and "
    "once at Amazon (Content & Devices > Preferences > Personal Document Settings) add your mail address to the approved "
    "senders. For your own reading only: articles keep their author and link, and there is one Kindle address, no list",
    'make monday.md friday.html --title "Week 52" --out week52.epub',
    writes="Writes only the file you name with make. Sends mail only with --yes.",
)

# https://digprjsurvey.amazon.com/csad/help/node/G5WYD9SAF7PGXRNA and T48rsVm3gY7KeGkKUk
ACCEPTED = [".epub", ".pdf", ".doc", ".docx", ".rtf", ".txt", ".html", ".htm", ".jpg", ".jpeg", ".png", ".gif", ".bmp"]
AMAZON_LIMIT = 50_000_000


@kindle_app.command("make", epilog='Example: co kindle make monday.md friday.html --title "Week 52" --out week52.epub')
def make(
    articles: List[Path] = typer.Argument(..., help="Saved articles in reading order: .md or .html, with their pictures beside them"),
    title: str = typer.Option(..., "--title", help="The book's name in the Kindle library"),
    out: Path = typer.Option(..., "--out", help="The .epub file to write"),
    language: Optional[str] = typer.Option(None, "--language", help="Such as fr or zh-Hant. Default: what the first article says, or a guess"),
    force: bool = typer.Option(False, "--force", help="Replace --out if it exists"),
):
    """Make one EPUB with a contents page from saved articles. Writes only --out on this computer and fetches nothing. The answer lists every picture that stayed out and how much text each article has, so a page saved behind a paywall shows."""
    from .kindle_book import read_article, write_book

    if out.suffix.lower() != ".epub" or not out.parent.is_dir():
        raise ExperimentError(f"--out {out} must be a name ending in .epub in a folder that exists. Next: check --out")
    if out.exists() and not force:
        raise ExperimentError(f"{out} exists already. Next: choose another --out, or add --force to replace it")
    if language and not re.fullmatch(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*", language):
        raise ExperimentError(f"--language {language} is no language code. Next: use one such as en, zh or pt-BR")
    pictures, read = {}, []
    for path in articles:
        try:
            read.append(read_article(path.expanduser(), pictures))
        except RecursionError:
            raise ExperimentError(f"{path} has too many tags inside each other to read. Next: save its text as .md") from None
    for article in read if language else []:
        article["lang"] = language
    write_book(out, title, read[0]["lang"], read, pictures)
    emit({"book": str(out), "size_mb": _mb(out), "language": read[0]["lang"], "pictures": len(pictures),
          "articles": [{name: article[name] for name in ("title", "author", "source", "link", "characters", "left_out")}
                       for article in read],
          "next": f'co kindle send "{out}"'})


def _mb(path: Path) -> float:
    return round(path.stat().st_size / 1_000_000, 2)


def _account(mail: Optional[str]) -> tuple:
    """(google or microsoft, its address): the account asked for, else the one that is connected."""
    from ....environment import load_environment
    from ....provider_credentials import resolve_provider_credentials

    load_environment()
    providers = {"gmail": "google", "outlook": "microsoft"}
    for provider in [providers[mail]] if mail else providers.values():
        record = resolve_provider_credentials(provider)
        if record.get("ACCESS_TOKEN") or record.get("REFRESH_TOKEN"):
            return provider, record.get("EMAIL") or "the connected account"
    raise ExperimentError(f"{mail or 'Neither gmail nor outlook'} is {'not ' if mail else ''}connected. "
                          f"Next: co auth {providers.get(mail, 'google')}")


def _check_file(file: Path, provider: str) -> None:
    from ....useful_tools.gmail import GMAIL_ATTACHMENT_LIMIT
    from ....useful_tools.outlook import OUTLOOK_ATTACHMENT_LIMIT

    if not file.is_file():
        raise ExperimentError(f"{file}: no such file. Next: co kindle make --help")
    if file.suffix.lower() not in ACCEPTED:
        raise ExperimentError(f"Amazon does not take {file.suffix or 'a file without an ending'} by mail, only "
                              f"{' '.join(ACCEPTED)}. Next: co kindle make --help")
    if file.suffix.lower() == ".epub" and not zipfile.is_zipfile(file):
        raise ExperimentError(f"{file} is not an EPUB inside, or it is damaged. Next: make or download it again")
    limits = {"google": ("Gmail", GMAIL_ATTACHMENT_LIMIT), "microsoft": ("Outlook", OUTLOOK_ATTACHMENT_LIMIT)}
    name, limit = min(limits[provider], ("Amazon", AMAZON_LIMIT), key=lambda one: one[1])
    if file.stat().st_size > limit:
        raise ExperimentError(f"{file} is {_mb(file)} MB and {name} takes {limit // 1_000_000} MB. Next: make two books, "
                              "or open https://www.amazon.com/sendtokindle in a browser, which takes 200 MB")


@kindle_app.command("send", epilog="Example: co kindle send week52.epub  |  co kindle send week52.epub --mail outlook --yes")
def send(
    file: Path = typer.Argument(..., help="An EPUB from co kindle make, or a PDF, Word, text, HTML or picture file"),
    mail: Optional[str] = typer.Option(None, "--mail", help="gmail or outlook, if both are connected. Default: gmail"),
    yes: bool = typer.Option(False, "--yes", help="Send it; without this, show what would be sent"),
):
    """Mail one file to the Kindle address in KINDLE_EMAIL. Sends it from your connected Gmail or Outlook with --yes; without it, prints a preview."""
    import mimetypes

    if mail not in (None, "gmail", "outlook"):
        raise ExperimentError(f"--mail {mail} is not gmail or outlook. Next: co kindle send --help")
    file, address = file.expanduser(), key("KINDLE_EMAIL").strip()
    if not re.fullmatch(r"[^\s,;@<>]+@(free\.)?kindle\.com", address, re.IGNORECASE):
        raise ExperimentError("KINDLE_EMAIL must be one address ending in @kindle.com. Amazon shows it under Content & "
                              "Devices > Preferences > Personal Document Settings. Next: co env set KINDLE_EMAIL <address>")
    provider, sender = _account(mail)
    _check_file(file, provider)
    if not mutation(yes, "mail a file to a Kindle", {"subject": file.stem, "attachment": file.name, "size_mb": _mb(file)},
                    target={"to": address, "from": sender},
                    note=f"Amazon takes it only if {sender} is on the approved senders list of that Kindle account. From an "
                    "address it does not know, Amazon mails a request to confirm within 48 hours, or drops it. A sent book "
                    "cannot be called back; it can be deleted on the Kindle or under Content & Devices."):
        return
    from ..gmail_commands import handle_gmail_send
    from ..outlook_commands import handle_outlook_send

    mimetypes.add_type("application/epub+zip", ".epub")  # Python's own list lacks it before 3.14
    handler = handle_gmail_send if provider == "google" else handle_outlook_send
    handler(address, file.stem, "Sent with co kindle.", attachments=[str(file)])
    print(f"Sent is not delivered: if the book does not appear, look for a mail from Amazon to {sender}.")
