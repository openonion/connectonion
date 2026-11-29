"""Measure every place of the reader: how fast it is there and how much is on its first screen (#2995).

uv run --python 3.13 --extra dev --with patchright python scripts/measure_rem_reader_places.py
Pass --root for a notebook (read only), --fixture reader|graph for an invented one, --markdown for a table.
Output is numbers and place names only; the rendered page is a temporary file and never enters the repository.

What is counted, per place, at 1440x900 and at 390x844 (docs/cli/rem-visual-system.md, "Density and speed budgets"):

  rendered_ms     from choosing the place in an open reader to the first frame that shows it
  interactive_ms  from choosing the place until its content has stopped changing and the page answers again
  nodes           elements in the whole document once the place is drawn
  blocks          distinct things on the first screen of the place's own content (BLOCKS below)
  controls        links, buttons and fields on that first screen
  words           words on that first screen (a Chinese character counts as one)
"""

import argparse
import json
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

SIZES = {"desktop": (1440, 900), "phone": (390, 844)}
# The places of the rail, then one record of each kind that has its own page design.
PLACES = {
    "Today": "#", "Waiting": "#view=open", "People": "#c=people", "Organisations": "#c=orgs",
    "Projects timeline": "#c=projects&v=timeline", "Projects list": "#c=projects&v=list", "Projects board": "#c=projects&v=board",
    "Keys": "#c=keys", "Knowledge graph": "#c=knowledge", "Knowledge entries": "#c=knowledge&view=entries",
    "Decisions": "#c=decisions", "Principles": "#c=principles", "Skills": "#c=skills", "Sessions": "#c=sessions",
    "Changes": "#view=changes",
}
RECORDS = {"Person record": "people", "Organisation record": "orgs", "Project record": "projects", "Entry record": "knowledge"}

# The record measured for a kind is its longest page that is not the owner's: the worst case, chosen the same way every run.
RECORD_ROUTES = """(kinds) => Object.fromEntries(Object.entries(kinds).map(([name, kind]) => {
  const pages = REM.records.filter(r => r.category === kind && r.path !== REM.owner && !r.private)
    .sort((a, b) => (b.text || '').length - (a.text || '').length || a.path.localeCompare(b.path));
  return [name, pages.length ? '#r=' + encodeURIComponent(pages[0].path) : null];
}))"""

# A block is one thing the eye has to take in on the first screen. Counted inside #main (the rail and the top bar
# are the same two blocks on every place and are not counted), with the page scrolled to its top:
#   1. only elements that are drawn and at least 8px inside the first screen count; words set inside a line
#      (a link, a citation mark) belong to their paragraph;
#   2. like siblings under one parent (rows of a list, cards of a column, columns of a board: two or more of the
#      same tag and first class) are one block, however many there are;
#   3. any other element is one block, unless it covers 15 % or more of the first screen's content area and holds a
#      drawn child: then it is a container, and its children are counted instead by the same rules.
BLOCKS = """() => {
  const main = document.querySelector('#main'), H = innerHeight, W = innerWidth, EDGE = 8, SHARE = 0.15, DEPTH = 8;
  const box = n => n.getBoundingClientRect();
  const drawn = n => {
    const s = getComputedStyle(n);
    if (s.display === 'none' || s.visibility === 'hidden' || Number(s.opacity) === 0 || n.classList.contains('visually-hidden')) return false;
    const b = box(n);
    return b.width > 1 && b.height > 1 && b.bottom > EDGE && b.top < H - EDGE && b.right > 0 && b.left < W;
  };
  // Words set inside a line (a link, a citation mark, a date) are part of their paragraph, never a block.
  const kids = n => [...n.children].flatMap(c => getComputedStyle(c).display === 'contents' ? kids(c) : [c])
    .filter(c => drawn(c) && getComputedStyle(c).display !== 'inline');
  const area = n => { const b = box(n);
    return Math.max(0, Math.min(b.right, W) - Math.max(b.left, 0)) * Math.max(0, Math.min(b.bottom, H) - Math.max(b.top, 0)); };
  const like = n => n.tagName + '.' + (n.classList[0] || '');
  const name = n => n.tagName.toLowerCase() + (n.classList[0] ? '.' + n.classList[0] : '');
  const whole = area(main) || W * H, found = [];
  const count = (n, depth) => {
    const all = kids(n), runs = new Map();
    for (const child of all) runs.set(like(child), (runs.get(like(child)) || 0) + 1);
    const said = new Set();
    for (const child of all) {
      const many = runs.get(like(child));
      if (many >= 2) { if (!said.has(like(child))) found.push(name(child) + ' x' + many); said.add(like(child)); }
      else if (depth < DEPTH && area(child) >= SHARE * whole && kids(child).length >= 1) count(child, depth + 1);
      else found.push(name(child));
    }
  };
  count(main, 0);
  const inView = n => drawn(n) && !n.closest('.visually-hidden');
  const controls = [...main.querySelectorAll('a[href], button, input, select, textarea, summary, [role="button"], [tabindex="0"]')].filter(inView).length;
  let words = 0;
  const walker = document.createTreeWalker(main, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = node.textContent.trim();
    if (!text || !node.parentElement || !inView(node.parentElement)) continue;
    const han = text.match(/[\\u3400-\\u9fff]/g) || [];
    words += han.length + (text.replace(/[\\u3400-\\u9fff]/g, ' ').match(/\\S+/g) || []).length;
  }
  return {blocks: found.length, names: found, controls, words, nodes: document.querySelectorAll('*').length,
          overflow_px: document.documentElement.scrollWidth - innerWidth};
}"""

# Choosing a place in an open reader: the first frame after #main changes is "rendered"; when #main has not gained
# or lost a node for QUIET ms and a zero-delay task has run, the place is "interactive". A drawing that only moves
# (the graph settling) changes attributes, not nodes, and does not hold the clock.
GO = """([route, quiet]) => new Promise(resolve => {
  const main = document.querySelector('#main'), start = performance.now();
  let first = 0, last = 0, timer = 0;
  const frame = () => requestAnimationFrame(() => requestAnimationFrame(() => { const now = performance.now(); first ||= now; last = now; }));
  const done = () => { watch.disconnect(); setTimeout(() => resolve({rendered_ms: (first || performance.now()) - start,
    interactive_ms: Math.max(last, first) - start || performance.now() - start - quiet}), 0); };
  const arm = () => { clearTimeout(timer); timer = setTimeout(done, quiet); };
  const watch = new MutationObserver(() => { frame(); arm(); });
  watch.observe(main, {childList: true, subtree: true});
  arm();
  if (location.hash === route || (!location.hash && route === '#')) { render(); } else location.hash = route;
})"""
QUIET_MS = 300


def chromium():
    try:
        from patchright.sync_api import sync_playwright
    except ImportError:
        from playwright.sync_api import sync_playwright
    return sync_playwright()


def routes(page):
    found = page.evaluate(RECORD_ROUTES, RECORDS, isolated_context=False)
    return {**PLACES, **{name: route for name, route in found.items() if route}}


def measure_place(page, route, runs=1):
    """One place in an open reader: leave it, come back `runs` times, keep the median clock and the last count."""
    clocks = []
    for _ in range(runs):
        page.evaluate(GO, ["#view=changes" if route != "#view=changes" else "#c=keys", QUIET_MS], isolated_context=False)
        clocks.append(page.evaluate(GO, [route, QUIET_MS], isolated_context=False))
    page.evaluate("scrollTo(0, 0)")
    clocks.sort(key=lambda clock: clock["interactive_ms"])
    return {**{key: round(value) for key, value in clocks[len(clocks) // 2].items()}, **page.evaluate(BLOCKS, isolated_context=False)}


def measure(path, runs=3, sizes=SIZES, only=None, locale="en-US"):
    """{size: {place: numbers}} for a rendered reader at `path`."""
    out = {}
    with chromium() as api:
        browser = api.chromium.launch(channel="chrome", headless=True)
        for size, (width, height) in sizes.items():
            page = browser.new_page(viewport={"width": width, "height": height}, locale=locale)
            page.goto(path.as_uri())
            page.wait_for_function("document.querySelector('#main')?.children.length > 0", timeout=120_000)
            load = page.evaluate("Math.round(performance.getEntriesByType('navigation')[0].domContentLoadedEventEnd)")
            out[size] = {"_load_ms": load}
            for name, route in routes(page).items():
                if only and name not in only:
                    continue
                out[size][name] = measure_place(page, route, runs)
            page.close()
        browser.close()
    return out


def fixture(kind, directory):
    sys.path.insert(0, str(REPO / "tests" / "fixtures"))
    if kind == "graph":
        import rem_graph_notebook
        return rem_graph_notebook.build(Path(directory) / "rem")
    import rem_reader_notebook
    return rem_reader_notebook.build(Path(directory) / "rem")


def markdown(results):
    lines = ["| Place | blocks 1440 | blocks 390 | controls 1440 | words 1440 | nodes | rendered ms | interactive ms |",
             "|---|---:|---:|---:|---:|---:|---:|---:|"]
    desktop, phone = results.get("desktop", {}), results.get("phone", {})
    for name, d in desktop.items():
        if name.startswith("_"):
            continue
        p = phone.get(name, {})
        lines.append(f"| {name} | {d['blocks']} | {p.get('blocks', '')} | {d['controls']} | {d['words']} | "
                     f"{max(d['nodes'], p.get('nodes', 0))} | {max(d['rendered_ms'], p.get('rendered_ms', 0))} | "
                     f"{max(d['interactive_ms'], p.get('interactive_ms', 0))} |")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--root", type=Path, help="a notebook to render and measure; it is only read")
    source.add_argument("--html", type=Path, help="an already rendered reader")
    source.add_argument("--fixture", choices=["reader", "graph"], default="reader")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--markdown", action="store_true", help="print one table instead of JSON")
    parser.add_argument("--names", action="store_true", help="keep the element names of each counted block")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="rem-places-") as directory:
        path = args.html
        if path is None:
            from connectonion.rem.reader import render
            path = Path(directory) / "reader.html"
            path.write_text(render(args.root or fixture(args.fixture, directory), local=True), encoding="utf-8")
        results = measure(path.resolve(), args.runs)
    if not args.names:
        for size in results.values():
            for numbers in size.values():
                if isinstance(numbers, dict):
                    numbers.pop("names", None)
    print(markdown(results) if args.markdown else json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
