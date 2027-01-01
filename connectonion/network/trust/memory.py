"""
Purpose: What the owner's notebook adds to a question: his principles and past decisions, and background on who it names
LLM-Note:
  Dependencies: imports from [rem.files.Notebook, rem.census, rem.store_build, rem.decision_authorship, all lazily] | imported by [judge.py, rem/earlier.py] | tested by [tests/unit/test_trust_memory.py]
  Data flow: decided(notebook, question, room) → (page, text) for every principle and the few decisions that share words with the question | background(notebook, nodes, room) → the pages of the people and places it names
  State/Effects: read-only. Private pages, untouched stubs and decisions whose speaker nobody could verify are left out
  Integration: exposes decided, background, and what rem/earlier.py shares: written_pages, closest, before

The two are kept apart because they are not worth the same. `decided` is the owner's own: the judge may quote it as
its rule. `background` also holds what other people wrote, so it helps the judge understand and is never a rule.
"""

import math
import re
from pathlib import Path

DECISIONS = 6              # how many past decisions one question is shown
PRINCIPLE_CHARS = 700      # of each: its sentence and why it keeps coming back
DECISION_CHARS = 1_500     # of each: what he chose, in his words, and why
PAGE_CHARS = 2_500         # of each page named

_COMMON = set('about after all also and any are ask but can did does for from had has have her him his how into its let '
              'may more must not now off one our out shall she should some than that the their them then there these '
              'they this was what when where which who will with would yes you your'.split())


def _words(text: str) -> set[str]:
    """Words worth matching on: Latin words of three letters or more, and every pair of neighbouring CJK characters."""
    text = text.casefold()
    latin = {word.rstrip('s') for word in re.findall(r'[^\W\d_]{3,}', text) if word.isascii()} - _COMMON
    runs = re.findall(r'[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]{2,}', text)
    return latin | {run[at:at + 2] for run in runs for at in range(len(run) - 1)}


def before(text: str, *headings: str) -> str:
    """The page up to the first of these lines, which hold sources and links and not what he decided."""
    return re.split(r'(?m)^(?:' + '|'.join(map(re.escape, headings)) + r')[ \t]*$', text)[0].strip()


def written_pages(book, category: str) -> dict[str, str]:
    """The category's pages that hold something and are not private; decisions nobody could tie to the owner are left out."""
    from ...rem.decision_authorship import UNVERIFIED
    from ...rem.census import written
    from ...rem.store_build import _privacy_kind
    found = {record: book.read(record) for record in book.list(category)}
    return {record: text for record, text in found.items()
            if written(text) and _privacy_kind(record, text, book.root) != 'private_page'
            and not (category == 'decisions' and UNVERIFIED in text)}


def closest(texts: dict[str, str], question: str, shared: int = 1) -> list[str]:
    """The pages that share at least `shared` words with the question, those sharing the rarest words first."""
    held = {record: _words(before(text, '## Sources')) for record, text in texts.items()}
    asked = _words(question)

    def closeness(record: str) -> float:
        return sum(math.log(1 + len(held) / sum(word in words for words in held.values())) for word in asked & held[record])

    return sorted((record for record in held if len(asked & held[record]) >= shared),
                  key=lambda record: (-closeness(record), record))


def _fit(found: list[tuple[str, str]], room: int) -> list[tuple[str, str]]:
    kept = []
    for name, text in found:
        room -= len(text)
        if room < 0:
            break
        kept.append((name, text))
    return kept


def decided(notebook: Path, question: str, room: int) -> list[tuple[str, str]]:
    """The owner's principles, then the past decisions closest to the question, as far as `room` characters go.

    A principle is general, so it need not share a word with the question. A decision is about one thing: only the
    few that share the rarest words with it are shown.
    """
    from ...rem.files import Notebook
    book = Notebook(Path(notebook))
    principles = [(record, before(text, 'Drawn from:', '## Drawn from', '## Sources')[:PRINCIPLE_CHARS])
                  for record, text in sorted(written_pages(book, 'principles').items())]
    texts = written_pages(book, 'decisions')
    decisions = [(record, before(texts[record], '## What it cost', '## Sources')[:DECISION_CHARS])
                 for record in closest(texts, question)[:DECISIONS]]
    return _fit(principles + decisions, room)


def background(notebook: Path, nodes, room: int) -> list[tuple[str, str]]:
    """The notebook's pages of these nodes (`people/mira-osei`), for the judge to understand the question."""
    from ...rem.files import CATEGORIES, Notebook
    book = Notebook(Path(notebook))
    wanted = {node + '.md' for node in nodes}
    found = [(record, before(text, '## Sources')[:PAGE_CHARS])
             for category in sorted({node.split('/')[0] for node in nodes} & set(CATEGORIES))
             for record, text in sorted(written_pages(book, category).items()) if record in wanted]
    return _fit(found, room)
