"""co deepl: files go out only with --yes, and nothing here is replaced or lost."""

import json

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import deepl
from connectonion.cli.main import app


class DeepL:
    """.states is what each look at the file answers; .refuse maps a path to an error answer."""

    def __init__(self):
        self.asked, self.key, self.refuse = [], "secret-key:fx", {}
        self.states = [{"status": "translating"}, {"status": "done", "billed_characters": 50000}]

    def answer(self, method, url, **kwargs):
        path = httpx.URL(url).path
        self.asked.append((url, kwargs))
        if path in self.refuse:
            status, message = self.refuse[path]
            return httpx.Response(status, json={"message": message})
        if path == "/v2/translate":
            return httpx.Response(200, json={"translations": [{"detected_source_language": "DE", "text": "See you"}]})
        if path == "/v2/document":
            return httpx.Response(200, json={"document_id": "D1", "document_key": "K1"})
        if path.endswith("/result"):
            return httpx.Response(200, content=b"translated")
        if path == "/v2/document/D1":
            return httpx.Response(200, json={"document_id": "D1", **(self.states.pop(0) if self.states[1:] else self.states[0])})
        return httpx.Response(200, json=[{"lang": "zh", "name": "Chinese", "usable_as_target": True, "usable_as_source": True}])


@pytest.fixture
def fake(monkeypatch, tmp_path):
    server = DeepL()
    monkeypatch.setattr(httpx, "request", server.answer)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: server.key)
    monkeypatch.setattr(deepl.time, "sleep", lambda seconds: None)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "offer.docx").write_bytes(b"original")
    return server


def run(*args, stdin=None):
    result = CliRunner().invoke(app, ["deepl", *args], input=stdin)
    result.said = f"{result.output} {result.exception}"
    assert "secret-key" not in result.said
    return result


def test_a_file_is_translated_and_saved_next_to_the_original(fake, tmp_path):
    result = run("file", "offer.docx", "--to", "zh", "--yes")
    assert result.exit_code == 0, result.said
    assert (tmp_path / "offer-zh.docx").read_bytes() == b"translated"
    assert (tmp_path / "offer.docx").read_bytes() == b"original"
    _, upload = fake.asked[0]
    assert upload["files"]["file"] == ("offer.docx", b"original") and upload["data"] == {"target_lang": "ZH"}
    assert json.loads(result.stdout.splitlines()[0])["characters_used"] == 50000


def test_a_preview_sends_nothing_and_names_the_cost_and_who_may_keep_it(fake, tmp_path):
    result = run("file", "offer.docx", "--to", "zh")
    assert result.exit_code == 0
    assert "50,000 characters" in result.output and "personal data" in result.output
    assert fake.asked == [] and not (tmp_path / "offer-zh.docx").exists()


@pytest.mark.parametrize("args,hint", [
    (["nope.docx", "--to", "zh"], "check the path"),
    ([".", "--to", "zh"], "check the path"),
    (["offer.docx", "--to", "zh", "--output", "offer.docx"], "another --output"),
    (["offer.docx", "--to", "zh", "--glossary", "G1"], "--from"),
])
def test_what_cannot_work_is_refused_before_the_file_leaves(args, hint, fake):
    result = run("file", *args, "--yes")
    assert result.exit_code == 1 and hint in result.said
    assert fake.asked == []


def test_a_word_list_goes_along_with_the_language_of_the_original(fake):
    run("file", "offer.docx", "--to", "zh", "--from", "en", "--glossary", "G1", "--yes")
    assert fake.asked[0][1]["data"] == {"target_lang": "ZH", "source_lang": "EN", "glossary_id": "G1"}


def test_deepls_reason_is_shown_and_nothing_is_saved(fake, tmp_path):
    fake.states = [{"status": "error", "error_message": "Source and target language are equal."}]
    result = run("file", "offer.docx", "--to", "zh", "--yes")
    assert result.exit_code == 1 and "language are equal" in result.said
    assert not (tmp_path / "offer-zh.docx").exists()


def test_a_slow_file_is_not_downloaded_and_says_that_nothing_was_charged(fake, monkeypatch):
    fake.states = [{"status": "queued"}]
    clock = iter(range(0, 1000, 8))
    monkeypatch.setattr(deepl.time, "monotonic", lambda: next(clock))
    result = run("file", "offer.docx", "--to", "zh", "--wait", "10", "--yes")
    assert result.exit_code == 1 and "longer --wait" in result.said
    assert not any(url.endswith("/result") for url, _ in fake.asked)


@pytest.mark.parametrize("status,hint", [(456, "co deepl usage"), (413, "too big"), (403, "The provider said: No access")])
def test_a_refused_upload_says_why(status, hint, fake):
    fake.refuse = {"/v2/document": (status, "No access")}
    result = run("file", "offer.docx", "--to", "zh", "--yes")
    assert result.exit_code == 1 and hint in result.said


@pytest.mark.parametrize("secret,host", [("secret-key:fx", "api-free.deepl.com"), ("secret-key", "api.deepl.com")])
def test_the_key_decides_between_the_free_and_the_paid_address(secret, host, fake):
    fake.key = secret
    run("text", "Bis morgen", "--to", "en-gb")
    url, kwargs = fake.asked[0]
    assert httpx.URL(url).host == host
    assert kwargs["headers"]["Authorization"] == f"DeepL-Auth-Key {secret}"


def test_a_text_can_come_from_stdin(fake):
    result = run("text", "-", "--to", "en-gb", stdin="Bis morgen\n")
    assert json.loads(result.stdout.splitlines()[0]) == {"text": "See you", "from": "DE", "to": "EN-GB"}
    assert fake.asked[0][1]["json"] == {"text": ["Bis morgen\n"], "target_lang": "EN-GB"}


@pytest.mark.parametrize("words", [" ", "x" * 120_001])
def test_an_empty_or_too_long_text_is_not_sent(words, fake):
    assert run("text", "-", "--to", "de", stdin=words).exit_code == 1
    assert fake.asked == []


def test_languages_show_the_codes_to_use(fake):
    assert json.loads(run("languages").stdout.splitlines()[0]) == [
        {"code": "zh", "name": "Chinese", "to": True, "from": True}]
