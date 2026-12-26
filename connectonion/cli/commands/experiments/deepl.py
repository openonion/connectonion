"""co deepl (#4398): translate a whole file, or a text, with DeepL."""

import time
from pathlib import Path
from typing import Optional

import typer

from .api import ExperimentError, emit, group, key, mutation, request, segment, text_file

deepl_app = group(
    "deepl",
    "DeepL: translate a Word, PowerPoint, PDF or subtitle file and keep its layout.",
    "make an API key at https://www.deepl.com/your-account/keys, then co env set DEEPL_API_KEY <key> --secret. On "
    "DeepL's free plan DeepL may keep what you send for ever, and forbids personal data",
    "file offer.docx --to zh",
    writes="Sends your text or file to DeepL; file previews until --yes. For one sentence, your own model is enough.",
)

FREE = "On DeepL's free plan DeepL may keep the file for ever, and its terms forbid personal data"
REASONS = {
    413: "The file is too big for DeepL (10 MB for most kinds on the free plan, 1 MB for text). Next: split it",
    456: "The characters of this DeepL plan are used up. Next: co deepl usage",
}
TO = typer.Option(..., "--to", help="Language to translate into, such as zh, zh-hant, en-us or de; co deepl languages")
FROM = typer.Option(None, "--from", help="Language of the original; left out, DeepL finds it")
GLOSSARY = typer.Option(None, "--glossary", help="Your own word list: an ID from co deepl glossaries")


def _deepl(path: str, **kwargs):
    secret = key("DEEPL_API_KEY")
    host = "api-free" if secret.endswith(":fx") else "api"  # DeepL marks the keys of its free API this way
    try:
        return request(f"https://{host}.deepl.com/{path}", headers={"Authorization": f"DeepL-Auth-Key {secret}"}, **kwargs)
    except ExperimentError as error:
        if error.status in REASONS:
            raise ExperimentError(REASONS[error.status], status=error.status) from None
        raise


def _languages(to: str, source: Optional[str], glossary: Optional[str]) -> dict:
    return {name: value for name, value in {"target_lang": to.upper(), "source_lang": source and source.upper(),
                                            "glossary_id": glossary}.items() if value}


@deepl_app.command("text", epilog='Example: co deepl text "Bis morgen" --to en-gb')
def text(
    words: str = typer.Argument(..., help="The text, or - to read stdin"),
    to: str = TO,
    source: Optional[str] = FROM,
    glossary: Optional[str] = GLOSSARY,
):
    """Translate a text and print it, with the language it was in. Sends the text to DeepL at once and uses its characters from your plan."""
    words = text_file("-") if words == "-" else words
    if not words.strip() or len(words.encode()) > 120_000:
        raise ExperimentError("DeepL takes a text of 1 to about 120,000 bytes here. Next: put it in a file and use co deepl file")
    answer = _deepl("v2/translate", method="POST", body={"text": [words], **_languages(to, source, glossary)})
    done = answer["translations"][0]
    emit({"text": done["text"], "from": done["detected_source_language"], "to": to.upper()})


@deepl_app.command("file", epilog="Example: co deepl file offer.docx --to zh --output offer-zh.docx --yes")
def file(
    path: Path = typer.Argument(..., help="docx, pptx, xlsx, pdf, html, txt, md, srt, vtt, json, odt, rtf, jpg, png and more"),
    to: str = TO,
    output: Optional[Path] = typer.Option(None, "--output", "--out", "-o", help="Left out: offer.docx becomes offer-zh.docx"),
    source: Optional[str] = FROM,
    glossary: Optional[str] = GLOSSARY,
    wait: int = typer.Option(600, min=10, max=7200, help="Seconds to wait for DeepL"),
    yes: bool = typer.Option(False, help="Send it; otherwise preview"),
):
    """Translate a whole file and save the result next to it. Sends the file to DeepL with --yes. The original stays as it is, and no file is replaced."""
    path = path.expanduser()
    if not path.is_file():
        raise ExperimentError(f"{path}: no such file. Next: check the path")
    output = (output or path.with_name(f"{path.stem}-{to.lower()}{path.suffix}")).expanduser()
    if output.exists():
        raise ExperimentError(f"{output} is already there, so nothing was sent. Next: choose another --output")
    if glossary and not source:
        raise ExperimentError("DeepL needs the language of the original to use a word list on a file. Next: add --from en")
    target = {"file": str(path), "bytes": path.stat().st_size, "output": str(output)}
    note = ("DeepL counts a Word, PowerPoint, PDF or picture file as 50,000 characters or more, however short it is, and a "
            f"text file as what it holds. co deepl usage shows what is left. {FREE}.")
    fields = _languages(to, source, glossary)
    if not mutation(yes, "Send this file to DeepL and save the translation", fields, target, note):
        return
    output.parent.mkdir(parents=True, exist_ok=True)
    sent = _deepl("v2/document", method="POST", form=fields, files={"file": (path.name, path.read_bytes())}, timeout=300)
    spent = _translated(sent, wait)
    answer = _deepl(f"v2/document/{segment(sent['document_id'])}/result", method="POST",
                    body={"document_key": sent["document_key"]}, whole=True, timeout=300)
    output.write_bytes(answer.content)
    emit({"saved": str(output), "bytes": len(answer.content), "characters_used": spent})


def _translated(sent: dict, wait: int) -> Optional[int]:
    """Look every 2 seconds until the file is ready, and return the characters it costs."""
    ends = time.monotonic() + wait
    while True:
        state = _deepl(f"v2/document/{segment(sent['document_id'])}", method="POST",
                       body={"document_key": sent["document_key"]})
        if state["status"] == "done":
            return state.get("billed_characters")
        if state["status"] == "error":
            raise ExperimentError(f"DeepL could not translate it: {state.get('error_message') or 'no reason given'}. "
                                  "Next: check that the file opens, and that --to is another language than its own")
        if time.monotonic() > ends:
            raise ExperimentError(f"DeepL is not ready after {wait} seconds. DeepL charges when a file is downloaded, and "
                                  "this one was not. Next: the same command with a longer --wait")
        time.sleep(2)


@deepl_app.command("usage", epilog="Example: co deepl usage")
def usage():
    """Show the characters used and the limit of your DeepL plan. Read-only."""
    emit(_deepl("v2/usage"))


@deepl_app.command("languages", epilog="Example: co deepl languages")
def languages():
    """List the languages for files, with the code for --to and --from. Read-only."""
    found = _deepl("v3/languages", params={"resource": "translate_document"})
    emit([{"code": one["lang"], "name": one["name"], "to": one["usable_as_target"], "from": one["usable_as_source"]}
          for one in found])


@deepl_app.command("glossaries", epilog="Example: co deepl glossaries")
def glossaries():
    """List your own word lists, for --glossary. Make them at deepl.com. Read-only."""
    emit(_deepl("v3/glossaries"))
