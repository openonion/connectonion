"""What the owner decided before that bears on the case in hand (#4165).

The night writes Decisions, and Principles where three decisions share a reason. A reply draft and a task now start
with the ones that match, so the owner isn't asked again what they settled already. Only what the owner decided is
here: a page whose speaker nobody could verify is left out, and so is a private one.
"""

from .files import Notebook

MOST = 5           # pages one draft or task is shown
SHARED = 2         # words a page and the case must share: one is a coincidence
SAID_CHARS = 400   # of each: what was decided, not why or where from


def _said(text: str) -> str:
    """A page's title and its first paragraph, on one line: the question and the choice, or the principle."""
    title, _, rest = text.strip().partition('\n')
    lead = next((part for part in rest.split('\n\n') if part.strip() and not part.lstrip().startswith('#')), '')
    said = ' '.join(f"{title.lstrip('# ').strip()}: {lead}".split()).removesuffix(':')
    return said if len(said) <= SAID_CHARS else said[:SAID_CHARS].rsplit(' ', 1)[0] + ' …'


def matching(root, case: str) -> list[dict]:
    """The owner's decisions and principles closest to `case`, as {page, said}; none is the usual answer."""
    from ..network.trust.memory import before, closest, written_pages
    book = Notebook(root)
    texts = {**written_pages(book, 'principles'), **written_pages(book, 'decisions')}
    return [{'page': record, 'said': _said(before(texts[record], 'Drawn from:', '## Drawn from', '## Sources'))}
            for record in closest(texts, case, SHARED)[:MOST]]
