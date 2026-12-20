"""Build the live HTML and immutable code exclusively from the installed reader."""
import json
from functools import lru_cache
from hashlib import sha256

from . import reader


def _url(text: str, suffix: str) -> str:
    return f"/rem/ui/{sha256(text.encode()).hexdigest()}.{suffix}"


# Keep the classic script's global bindings: the offline reader and browser
# share handlers. The loader starts JSON in parallel with the graph library.
_LOADER = """<style>
body:has(#rem-start) .app { visibility:hidden }
#rem-start { position:fixed; inset:0; z-index:100; display:grid; place-content:center; justify-items:center;
  gap:1rem; padding:1rem; color:var(--ink); background:var(--well, #edf0f2); font:inherit }
#rem-start button { min-height:44px; padding:0 1.5rem; cursor:pointer; color:var(--ink);
  background:var(--paper, white); border:1px solid var(--rule); border-radius:2rem; font:inherit }
</style>
<div id="rem-start" role="status">REM…</div>
<script>
(async () => {
  const status = document.getElementById("rem-start");
  const zh = /^zh/i.test(navigator.language);
  const retry = () => {
    const button = document.createElement("button");
    button.textContent = zh ? "重试" : "Retry";
    button.onclick = () => location.reload();
    status.replaceChildren(zh ? "暂时无法读取 REM。 " : "Could not load REM. ", button);
  };
  // Cover stalled scripts as well as JSON. A slow response can still recover.
  const deadline = setTimeout(retry, 12000);
  try {
    const graph = document.createElement("script");
    graph.id = "graph-d3";
    graph.src = "__GRAPH__";
    const ready = new Promise((resolve, reject) => {
      graph.onload = resolve;
      graph.onerror = reject;
      document.head.append(graph);
    });
    const [response] = await Promise.all([
      fetch("/rem/start.json", {cache:"no-store", signal:AbortSignal.timeout?.(30000)}), ready
    ]);
    if (!response.ok) throw Error();
    const data = await response.json();
    if (!data?.live || !Array.isArray(data.records)) throw Error();
    window.REM = data;
    const app = document.createElement("script");
    app.src = "__APP__";
    app.onload = () => { clearTimeout(deadline); status.remove(); };
    app.onerror = () => { clearTimeout(deadline); retry(); };
    document.head.append(app);
  } catch { clearTimeout(deadline); retry(); }
})();
</script>"""


@lru_cache(maxsize=1)
def _bundle(fingerprint: str) -> tuple[dict[str, tuple[str, str]], str]:
    template = reader.TEMPLATE.read_text(encoding="utf-8")
    head, rest = template.split("<style>", 1)
    css, rest = rest.split("</style>", 1)
    css = css.replace("/*__REM_FONTS__*/", reader._reader_fonts(), 1)
    middle, rest = rest.split('<script id="graph-d3">', 1)
    script, tail = rest.split("<script>", 1)[1].split("</script>", 1)
    graph = reader.D3.read_text(encoding="utf-8")
    code = script.replace(reader.PLACEHOLDER, "window.REM", 1)
    styles, library, app = _url(css, "css"), _url(graph, "js"), _url(code, "js")
    assets = {styles: ("text/css", css), library: ("text/javascript", graph), app: ("text/javascript", code)}
    shell = (head + f'<link rel="stylesheet" href="{styles}"><link rel="preload" as="script" href="{app}">'
             + middle + _LOADER.replace("__APP__", app).replace("__GRAPH__", library) + tail.replace("/*__REM_DETAIL__*/", "", 1))
    return assets, shell


def bundle() -> tuple[dict[str, tuple[str, str]], str]:
    # A long-running Host can observe a newly installed template.
    return _bundle(reader._reader_install()[1])


def publication(full: dict) -> dict[str, str]:
    """Publish a JSON sibling with the live shell in one manifest transaction."""
    if '<script id="graph-d3">' not in reader.TEMPLATE.read_text(encoding="utf-8"):
        return {"live.html": reader._page(full, live=True)}
    _, shell = bundle()
    data = reader._live_payload(full)
    return {"live.html": shell, "start.json": json.dumps(data, ensure_ascii=False, default=str, separators=(",", ":"))}
