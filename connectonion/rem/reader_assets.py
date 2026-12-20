"""Reuse only installed reader code across authenticated browser visits.

The cache has no notebook argument. Unknown or older documents remain intact,
including file exports used as a temporary fallback by the local server.
"""
from functools import lru_cache
from hashlib import sha256

from . import reader


def _url(text: str, suffix: str) -> str:
    return f"/rem/ui/{sha256(text.encode()).hexdigest()}.{suffix}"


@lru_cache(maxsize=1)
def bundle() -> tuple[dict[str, tuple[str, str]], tuple[str, ...]]:
    template = reader.TEMPLATE.read_text(encoding="utf-8")
    css = template.split("\n<style>", 1)[1].split("</style>", 1)[0]
    css = css.replace("/*__REM_FONTS__*/", reader._reader_fonts(), 1)
    graph = reader.D3.read_text(encoding="utf-8")
    script = template.split('<script id="graph-d3">', 1)[1].split("<script>", 1)[1].split("</script>", 1)[0]
    before, after = script.split(reader.PLACEHOLDER)
    code = before + 'JSON.parse(document.getElementById("rem-data").textContent)' + after
    styles, library, app = _url(css, "css"), _url(graph, "js"), _url(code, "js")
    assets = {styles: ("text/css", css), library: ("text/javascript", graph), app: ("text/javascript", code)}
    return assets, (f"<style>{css}</style>", f'<link rel="stylesheet" href="{styles}">',
                    f'<script id="graph-d3">{graph}</script>\n<script>{before}', after + "</script>",
                    f'<script id="graph-d3" src="{library}"></script>\n<script id="rem-data" type="application/json">',
                    f'</script>\n<script src="{app}"></script>')


def browser_document(page: str) -> str:
    """Split only exact package matches. Never publish bytes from a saved page as code."""
    _, (css, link, start, end, prefix, suffix) = bundle()
    left = page.find(start)
    if left < 0 or css not in page:
        return page
    data = left + len(start)
    right = page.find(end, data)
    if right < 0 or not page.startswith("{", data):
        return page
    return page[:left].replace(css, link, 1) + prefix + page[data:right] + suffix + page[right + len(end):]
