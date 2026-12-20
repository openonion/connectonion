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
    encoded = _encode(data)
    if not data.get("today_queue") or len(encoded) < 100_000 or data.get("shared"):
        return {"live.html": shell, "start.json": encoded, "continuation.json": "{}"}
    generation = sha256(encoded.encode()).hexdigest()
    first, rest = _queue_start(data)
    return {"live.html": shell, "start.json": _encode(dict(first, continuation=generation)),
            "continuation.json": _encode({"generation": generation, "data": rest})}


def _encode(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, default=str, separators=(",", ":"))


def _queue_start(data: dict) -> tuple[dict, dict]:
    """Keep the overview and its thread labels. Preserve the original order on expansion."""
    from .reader_model import _source_ids

    first, rest = data.copy(), {}
    for key in ("mail_versions", "night_outcomes", "night_runs", "inferred_projects", "chat_activity",
                "source_labels", "approval_outcomes", "idle_people", "tags", "status", "calendar",
                "day_plan", "week_additions", "brief_logs", "night_stall"):
        if key in data:
            rest[key] = data[key]
            first[key] = type(data[key])()
    rows = first["today_queue"] = []
    rest["today_queue"] = []
    for row in data["today_queue"]:
        if row.get("bucket") in ("mine", "theirs", "backlog") or row.get("closed"):
            rest["today_queue"].append(len(rows))
            rows.append(row)
        else:
            rest["today_queue"].append(row)
    paths = {row.get(key) for row in rows for key in ("record", "counterpart")} | {data.get("owner")}
    active = {row.get("record") for row in rows
              if row.get("bucket") in ("mine", "theirs") and not row.get("closed")}
    records = first["records"] = []
    rest["records"] = []
    for record in data["records"]:
        if record["path"] in active or record.get("category") == "bots":
            rest["records"].append(len(records))
            records.append(record)
        else:
            rest["records"].append(record)
            if record["path"] in paths:
                records.append(dict(record, text="", translations={}))
    sources = _source_ids(records)
    rest["source_context"] = data.get("source_context", {})
    first["source_context"] = {
        key: {k: v for k, v in value.items() if k in ("sender", "participants", "thread", "source", "time")}
        for key, value in rest["source_context"].items() if key in sources
    }
    rest["drafts"] = data.get("drafts", [])
    first["drafts"] = [{k: v for k, v in draft.items()
                        if k in ("id", "version", "private", "thread", "provider", "status")}
                       for draft in rest["drafts"]]
    return first, rest


def continuation(root, query: dict) -> tuple[int, str]:
    """Only serve the current authenticated reader generation, never a client path."""
    path = reader.page_path(root, "continuation.json")
    saved = json.loads((reader._read(path) if path else None) or "{}")
    if not saved or query.get("generation") != [saved["generation"]]:
        return 409, "{}"
    data = saved["data"]
    if "draft" in query:
        index = query["draft"][0]
        if not index.isascii() or not index.isdecimal() or len(index) > 9 or int(index) >= len(data["drafts"]):
            return 404, "{}"
        data = data["drafts"][int(index)]
    return 200, _encode(data)
