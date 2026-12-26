"""Openings at companies you choose (#4291), from Greenhouse and Lever. Its jobs.json keeps what was seen."""

import html
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

import httpx
import typer

from .api import ExperimentError, emit, group, request, segment

jobs_app = group(
    "jobs",
    "Jobs: openings at companies you choose, which ones are new, and a file to prepare an application in.",
    "none, no sign-in. A company is followed by the address of its job board, such as boards.greenhouse.io/NAME or "
    "jobs.lever.co/NAME. Neither service can search across all companies",
    'ls --match "machine learning" --location Sydney',
    writes="Changes only files on this computer. It never sends an application: the person does, on the company's page.",
)

SERVICES = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards",
    "lever": "https://api.lever.co/v0/postings",
    "lever-eu": "https://api.eu.lever.co/v0/postings",
}
HOSTS = {"boards.greenhouse.io": "greenhouse", "job-boards.greenhouse.io": "greenhouse",
         "jobs.lever.co": "lever", "jobs.eu.lever.co": "lever-eu"}
PAY_FIELD = {"greenhouse": "pay_input_ranges", "lever": "salaryRange", "lever-eu": "salaryRange"}
CHOICES_SHOWN = 15

JOB = typer.Argument(..., help="The job's id from co jobs ls, or its address on Greenhouse or Lever")
MATCH = typer.Option(None, "--match", "-m", help="Words that must all be in the job's title")
LOCATION = typer.Option(None, "--location", "-l", help="Text in the location, as the company writes it")
LIMIT = typer.Option(20, "--limit", "-n", min=1, max=500, help="How many jobs, the newest first")


def _state_file() -> Path:
    from ....environment import global_config_dir

    global_config_dir().mkdir(parents=True, exist_ok=True)
    return global_config_dir() / "jobs.json"


def _followed() -> dict:
    """{company: the ids of the openings already shown}."""
    return json.loads(_state_file().read_text(encoding="utf-8")) if _state_file().exists() else {}


def _save(followed: dict) -> None:
    part = _state_file().with_suffix(".part")
    part.write_text(json.dumps(followed), encoding="utf-8")
    part.replace(_state_file())


def _parse(text: str) -> tuple:
    """(service, company, job or None) from a board's or a job's address, or from an id such as lever/spotify/223f."""
    host, _, path = re.sub(r"[?#].*", "", text.split("://", 1)[-1]).partition("/")
    parts = [unquote(part) for part in path.split("/") if part]
    service = HOSTS.get(host.lower()) or (host if host in SERVICES else None)
    if service == "greenhouse" and parts[1:2] == ["jobs"]:
        parts.pop(1)
    if not service or not parts:
        raise ExperimentError(f"{text} is not a job board that can be read here. Next: open one of the company's jobs and "
                              f"give its address, if it is on {', '.join(HOSTS)}")
    return service, parts[0], parts[1] if len(parts) > 1 else None


def _get(service: str, company: str, number: str = None):
    path = ("/jobs" if service == "greenhouse" else "") + (f"/{segment(number)}" if number else "")
    params = {"mode": "json"}
    if service == "greenhouse":
        params = {"questions": "true", "pay_transparency": "true"} if number else {}
    try:
        return request(f"{SERVICES[service]}/{segment(company)}{path}", params=params)
    except ExperimentError as error:
        if error.status != 404:
            raise
        raise ExperimentError(f"{service}/{company}: {f'job {number}' if number else 'the board'} is closed, or was never "
                              "there. Next: open the company's jobs page and check where it leads") from None


def _job(service: str, company: str, raw: dict) -> dict:
    if service == "greenhouse":
        # updated_at is no use here: it can change for a whole board in the same second.
        title, location, posted = raw["title"], (raw.get("location") or {}).get("name") or "", raw.get("first_published")
        when = datetime.fromisoformat(posted) if posted else None
    else:
        where = raw.get("categories") or {}
        places = where.get("allLocations") or [where.get("location")]
        title, location, posted = raw["text"], "; ".join(filter(None, places)), raw.get("createdAt")
        when = datetime.fromtimestamp(posted / 1000, timezone.utc) if posted else None
    return {
        "id": f"{service}/{company}/{raw['id']}",
        "title": title.strip(),
        "company": raw.get("company_name") or company,
        "location": location,
        **({"workplace": raw["workplaceType"]} if raw.get("workplaceType") else {}),
        "posted": when.astimezone(timezone.utc).date().isoformat() if when else None,
        "url": raw.get("absolute_url") or raw.get("hostedUrl"),
    }


def _openings(board: str) -> list:
    service, company = board.split("/", 1)
    raw = _get(service, company)
    return [_job(service, company, one) for one in (raw["jobs"] if service == "greenhouse" else raw)]


def _read_all(followed: dict) -> tuple:
    """Every opening at the followed companies, newest first, and the companies that could not be read, with why."""
    if not followed:
        raise ExperimentError("No company is followed yet. Next: co jobs add https://boards.greenhouse.io/NAME")
    jobs, unread = [], {}
    for board in followed:
        try:
            jobs += _openings(board)
        except (ExperimentError, httpx.HTTPError) as error:  # one closed board must not hide the other companies
            unread[board] = (str(error) or type(error).__name__).splitlines()[0]
    if len(unread) == len(followed):
        raise ExperimentError(f"No board could be read: {unread}. Next: check the internet connection, then co jobs ls")
    return sorted(jobs, key=lambda job: job["posted"] or "", reverse=True), unread


def _print(jobs: list, unread: dict, match: str, location: str, limit: int) -> list:
    """Print the jobs that fit and return those that were printed."""
    found = [job for job in jobs if (location or "").casefold() in job["location"].casefold()
             and all(word in job["title"].casefold() for word in (match or "").casefold().split())]
    answer = {"jobs": found[:limit], "more_that_fit": max(0, len(found) - limit), "looked_at": len(jobs),
              "not_read": unread}
    if jobs and not found:
        places = " | ".join(sorted({job["location"] for job in jobs})[:25])
        answer["note"] = f"None fits. Sydney, say, does not find 'Remote, Australia'. Places the companies name: {places}"
    elif not jobs:
        answer["note"] = "No opening here that was not shown before, or none is open."
    emit(answer)
    return found[:limit]


@jobs_app.command("add", epilog="Example: co jobs add https://boards.greenhouse.io/example")
def add(board: str = typer.Argument(..., help="The address of the company's job board on Greenhouse or Lever")):
    """Follow a company. co jobs new then shows what opens later. Changes a file on this computer."""
    service, company, _ = _parse(board)
    name, followed = f"{service}/{company}", _followed()
    jobs = _openings(name)
    followed.setdefault(name, [job["id"] for job in jobs])
    _save(followed)
    emit({"following": name, "company": jobs[0]["company"] if jobs else company, "open_now": len(jobs),
          "all_followed": list(followed)})


@jobs_app.command("rm", epilog="Example: co jobs rm greenhouse/example")
def rm(board: str = typer.Argument(..., help="The company, such as greenhouse/example, or its board's address")):
    """Stop following a company. Changes a file on this computer."""
    followed = _followed()
    name = "/".join(_parse(board)[:2])
    if name not in followed:
        raise ExperimentError(f"{name} is not followed. Followed: {', '.join(followed) or 'none'}. Next: co jobs rm --help")
    del followed[name]
    _save(followed)
    emit({"stopped": name, "all_followed": list(followed)})


@jobs_app.command("ls", epilog='Example: co jobs ls --match "machine learning" --location Sydney')
def ls(match: str = MATCH, location: str = LOCATION, limit: int = LIMIT):
    """List the openings at every company you follow. Read-only."""
    _print(*_read_all(_followed()), match, location, limit)


@jobs_app.command("new", epilog="Example: co jobs new --match engineer")
def new(match: str = MATCH, location: str = LOCATION, limit: int = LIMIT):
    """List openings not shown before, each one once. Those that do not fit your words stay new. Changes a file on this computer."""
    followed = _followed()
    jobs, unread = _read_all(followed)
    seen = {job for ids in followed.values() for job in ids}
    fresh = [job for job in jobs if job["id"] not in seen]
    for job in _print(fresh, unread, match, location, limit):
        followed[job["id"].rsplit("/", 1)[0]].append(job["id"])
    _save(followed)


def _plain(markup: str) -> str:
    """HTML as text. Greenhouse escapes its HTML once more inside the JSON."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html.unescape(markup), "html.parser")
    for item in soup.find_all("li"):
        item.insert(0, "- ")
    for block in soup.find_all(["p", "li", "div", "br", "h1", "h2", "h3", "h4", "ul", "ol"]):
        block.append("\n")
    return "\n".join(filter(None, (" ".join(line.split()) for line in soup.get_text().splitlines())))


def _one(text: str) -> tuple:
    service, company, number = _parse(text)
    if not number:
        raise ExperimentError(f"{text} names a company, not a job. Next: co jobs ls, and give a job's id")
    raw = _get(service, company, number)
    return _job(service, company, raw), raw


@jobs_app.command("show", epilog="Example: co jobs show greenhouse/example/44735")
def show(job: str = JOB):
    """Show one job: its text, pay if the company gives it, and the page where a person applies. Read-only."""
    row, raw = _one(job)
    if "content" in raw:
        text = _plain(raw["content"])
    else:
        lists = "\n".join(f"{part['text']}\n{_plain(part['content'])}" for part in raw.get("lists") or [])
        text = "\n".join(filter(None, [raw.get("descriptionPlain"), lists, raw.get("additionalPlain")]))
    emit({**row, "apply": raw.get("applyUrl") or row["url"], "deadline": raw.get("application_deadline"),
          "pay": raw.get(PAY_FIELD[row["id"].split("/")[0]]) or None, "text": text})


def _question(asked: dict) -> str:
    fields = [field for field in asked["fields"] if field["type"] != "input_hidden"]
    if not fields:
        return ""
    choices = [str(value["label"]) for value in fields[0].get("values") or []]  # the world's countries, at worst
    more = f" | and {len(choices) - CHOICES_SHOWN} more" if len(choices) > CHOICES_SHOWN else ""
    kind = "a file" if fields[0]["type"] == "input_file" else "choose from: " if choices else "text"
    return f"### {asked['label'].strip()}\n({'required' if asked['required'] else 'optional'}, {kind}{' | '.join(choices[:CHOICES_SHOWN])}{more})\n\n\n"


def _draft(row: dict, raw: dict, resume: Path) -> str:
    asked = "".join(map(_question, (raw.get("questions") or []) + (raw.get("location_questions") or [])))
    if "questions" not in raw:
        asked = "Lever does not tell programs what a form asks. Open the page above to see its questions.\n\n"
    if raw.get("compliance") or raw.get("demographic_questions"):
        asked += "The page also asks about the person's identity. Those questions are left for them to answer there.\n\n"
    return (f"# {row['title']}, {row['company']}\n\n- Job: {row['id']}\n- Location: {row['location']}\n"
            f"- Apply on this page: {raw.get('applyUrl') or row['url']}\n- Resume: {resume.name}\n\n"
            f"## Questions on the form\n\n{asked}## Cover letter\n\n")


@jobs_app.command("prepare", epilog="Example: co jobs prepare greenhouse/example/44735 --resume resume.pdf")
def prepare(job: str = JOB, resume: Path = typer.Option(..., "--resume", help="The resume; the draft is saved next to it")):
    """Save a draft next to the resume: the form's questions, with room for answers and a letter. Creates one file and sends nothing."""
    resume = resume.expanduser()
    if not resume.is_file():
        raise ExperimentError(f"--resume {resume}: no such file. Next: check the path")
    row, raw = _one(job)
    name = re.sub(r"[^A-Za-z0-9-]+", "-", row["id"].split("/", 1)[1])
    path = resume.with_name(f"application-{name}.md")
    if path.exists():
        raise ExperimentError(f"{path} exists and may hold answers already. Next: go on in that file, or move it away")
    path.write_text(_draft(row, raw, resume), encoding="utf-8")
    emit({"draft": str(path), "apply": raw.get("applyUrl") or row["url"],
          "next": "Fill in the draft from the resume and what the user told you, and leave open what neither says. "
                  "The person reads it and applies on that page."})
