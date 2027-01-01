"""The everyday recipes (#4406): every command they name exists, and their steps work on made-up data.

A recipe is text that an agent follows. What can be checked without a model is that the text and the commands agree.
"""

import base64
import re
import shlex
from email.utils import format_datetime
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
import typer.main
from typer.testing import CliRunner

from connectonion.cli.commands import gmail_commands
from connectonion.cli.main import app
from connectonion.useful_tools.gmail import Gmail

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "connectonion/useful_skills/everyday"
RECIPES = sorted(file for file in FOLDER.glob("*.md") if file.name != "SKILL.md")
MESSAGE_ID = "18f2c3b4a5d6e7f8"
runner = CliRunner()


def commands(file: Path) -> list:
    """Each `co ...` line in the code blocks and each `co ...` in the text that has arguments."""
    text = file.read_text(encoding="utf-8")
    blocks = [line.strip() for block in re.findall(r"```bash\n(.*?)```", text, re.S) for line in block.splitlines()]
    inline = re.findall(r"`(co [^`\n]+)`", re.sub(r"```.*?```", "", text, flags=re.S))
    found = [line for line in blocks if line.startswith("co ")] + [line for line in inline if len(line.split()) > 2]
    return [shlex.split(line.replace("<message-id>", MESSAGE_ID))[1:] for line in found]


ALL = [(file.stem, words) for file in RECIPES for words in commands(file)]


@pytest.mark.parametrize("recipe,words", ALL, ids=lambda value: value if isinstance(value, str) else " ".join(value[:2]))
def test_every_command_in_a_recipe_exists_and_takes_these_arguments(recipe, words):
    command, rest = typer.main.get_command(app), list(words)
    while hasattr(command, "commands"):
        assert rest and rest[0] in command.commands, f"{recipe}: co {' '.join(words)}"
        command = command.commands[rest.pop(0)]
    command.make_context(words[0], rest)  # reads the arguments and checks them, and runs nothing


def test_the_index_and_the_guide_name_every_recipe():
    index = (FOLDER / "SKILL.md").read_text(encoding="utf-8")
    guide = (ROOT / "docs/cli/recipes.md").read_text(encoding="utf-8")
    assert len(RECIPES) == 3
    for file in RECIPES:
        assert f"]({file.name})" in index
        assert file.name in guide


@pytest.mark.parametrize("file", RECIPES, ids=lambda file: file.stem)
def test_every_recipe_says_what_it_never_does(file):
    text = file.read_text(encoding="utf-8")
    assert "\n## Never\n" in text and "\nResult: " in text
    assert len(text.splitlines()) < 80  # read while somebody waits


def test_copy_brings_the_whole_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["copy", "everyday"]).exit_code == 0
    copied = tmp_path / ".co/skills/everyday"
    assert {file.name for file in copied.glob("*.md")} == {"SKILL.md", *(file.name for file in RECIPES)}


# -- Subscriptions, in an invented mailbox -------------------------------------------

def mail(number, day, sender, subject, body):
    date = format_datetime(datetime(2026, *day, 9, tzinfo=timezone.utc))
    return {"id": f"mail{number}", "snippet": body[:90], "labelIds": [], "payload": {
        "mimeType": "text/plain", "body": {"data": base64.urlsafe_b64encode(body.encode()).decode()},
        "headers": [{"name": "From", "value": sender}, {"name": "Subject", "value": subject},
                    {"name": "Date", "value": date}]}}


MAILBOX = [
    mail(1, (12, 3), "Tune Box <billing@tunebox.example>", "Your receipt",
         "You paid 11.99 EUR for December. Next payment: 3 January 2027. Cancel under tunebox.example, Account."),
    mail(2, (11, 3), "Tune Box <billing@tunebox.example>", "Your receipt", "You paid 11.99 EUR for November."),
    mail(3, (10, 20), "Photo Shelf <hello@photoshelf.example>", "Your membership renews every year",
         "We charged 60.00 EUR. It renews on 20 October 2027 unless you cancel."),
    mail(4, (12, 20), "Corner Shoes <shop@shoes.example>", "Receipt for your order", "You paid 79.00 EUR. Thank you."),
    mail(5, (12, 21), "Tune Box <help@tune-box-refunds.example>", "Subscription problem: cancel here",
         "Your subscription renews at 119.99 EUR. Cancel here: https://tune-box-refunds.example/cancel"),
]


class Mailbox:
    """The three calls that co gmail search and read make, answering from MAILBOX."""

    def users(self):
        return self

    messages = users

    def getProfile(self, userId):
        return self._answer({"emailAddress": "me@home.example"})

    def list(self, userId, q, maxResults, **_):
        words = re.search(r"subject:\((.*?)\)", q)[1].lower().split(" or ")
        subject = {one["id"]: one["payload"]["headers"][1]["value"].lower() for one in MAILBOX}
        hits = [{"id": one["id"]} for one in MAILBOX if any(word in subject[one["id"]] for word in words)]
        return self._answer({"messages": hits[:maxResults], **({"nextPageToken": "x"} if len(hits) > maxResults else {})})

    def get(self, userId, id, **_):
        return self._answer(next(one for one in MAILBOX if one["id"] == id))

    def _answer(self, value):
        self.execute = lambda **_: value
        return self


@pytest.fixture
def mailbox(monkeypatch, tmp_path):
    client = Gmail.__new__(Gmail)
    monkeypatch.setattr(client, "_get_service", lambda: Mailbox(), raising=False)
    monkeypatch.setattr(gmail_commands, "_gmail", lambda *_, **__: client)
    monkeypatch.setattr(gmail_commands, "INBOX_CACHE", tmp_path / "inbox.json")

    def run(*words):
        result = runner.invoke(app, list(words))
        assert result.exit_code == 0, (result.output, result.exception)
        return result.output

    return run


def test_the_two_searches_find_every_subscription_and_the_trick(mailbox):
    searches = [words for words in commands(FOLDER / "subscriptions.md") if words[:2] == ["gmail", "search"]]
    seen = "".join(mailbox(*words) for words in searches)
    assert len(searches) == 2
    assert set(re.findall(r"ID: (mail\d)", seen)) == {"mail1", "mail2", "mail3", "mail4", "mail5"}
    assert "@tunebox.example" in seen and "@tune-box-refunds.example" in seen  # the domains the recipe compares


def test_a_search_that_was_cut_says_so_in_the_words_of_the_recipe(mailbox):
    assert "more available: yes" in mailbox("gmail", "search", "subject:(receipt)", "-n", "1")
    assert "more available: yes" in (FOLDER / "subscriptions.md").read_text(encoding="utf-8")


def test_the_newest_mail_gives_amount_next_date_and_where_to_cancel(mailbox):
    told = mailbox("gmail", "read", "mail1")
    assert "11.99 EUR" in told and "3 January 2027" in told and "tunebox.example, Account" in told


# -- New words, with an invented deck ------------------------------------------------

def test_a_word_is_looked_up_then_added_with_the_tag_that_undoes_it(monkeypatch):
    asked = []

    def respond(method, url, **sent):
        asked.append(sent["json"])
        return httpx.Response(200, json={"error": None, "result": {"findCards": [], "cardsInfo": [], "addNote": 7,
                                                                   "deckNamesAndIds": {"French": 1}}[sent["json"]["action"]]})

    monkeypatch.setattr(httpx, "request", respond)
    for words in commands(FOLDER / "new-words.md"):
        if words[0] == "anki" and words[1] != "sync":
            assert runner.invoke(app, words).exit_code == 0, words
    [note] = [call["params"]["note"] for call in asked if call["action"] == "addNote"]
    assert note["fields"]["Back"].startswith("the cat<br>") and note["tags"] == ["co-2026-12-26"]
    assert {"action": "findCards", "version": 6, "params": {"query": "tag:co-2026-12-26"}} in asked


# -- Paper mail ----------------------------------------------------------------------

def test_the_reminders_can_be_previewed_before_anybody_signs_in():
    writes = [words for words in commands(FOLDER / "paper-mail.md") if "--yes" in words]
    assert {words[0] for words in writes} == {"gtasks", "todoist", "gcalendar"}
    for words in writes:
        result = runner.invoke(app, [word for word in words if word != "--yes"])
        assert result.exit_code == 0, (words, result.output)
        assert "water bill" in result.output and "2027-01" in result.output or words[0] == "todoist"
