"""Tags: the `- Tags:` line on a page, the one vocabulary, and how a query finds a tag (#3093).

The page is the source of truth: the last line of its `## Facts` section,
`- Tags: 9900 [3], student [3], harbour-university [1]`, the format session pages
already carry. `.state/tags.json` holds only what a page cannot: each slug's
label, kind and aliases. Counts are read off the pages every time, so they never
disagree with them. docs/cli/rem-tags.md is the contract.
"""

import re
import threading
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from .files import read_json, state_path, write_json

TAG_KINDS = ("course", "team", "organisation", "project", "role", "topic", "place", "privacy")
PRIVACY_LABELS = {"personal": "私人", "sensitive": "敏感"}
PRIVATE = re.compile(r"[\[［]#?(personal|sensitive|private)[\]］]", re.I)
COVER_SETS = {"all": (), "cover": ("sensitive",), "shared": ("sensitive",),
              "public": ("personal", "sensitive"), "passages": ("personal", "sensitive")}


def privacy_marks(text: str) -> set[str]:
    return {"personal" if mark.lower() == "private" else mark.lower() for mark in PRIVATE.findall(text)}


def keep_privacy(original: str, replacement: str) -> str:
    """A computed replacement inherits the original line's privacy labels."""
    for match in PRIVATE.finditer(original):
        if not privacy_marks(match[0]) <= privacy_marks(replacement):
            replacement += " " + match[0]
    return replacement


def privacy_level(text: str) -> str:
    marks = privacy_marks(text)
    return "sensitive" if "sensitive" in marks else "personal" if marks else ""


# Kinds that name something: their evidence must contain the name.
NAMED_KINDS = ("course", "team", "organisation", "project", "place")
CATCH_ALL = {"misc", "general", "other", "workflow", "platform", "tools", "automation", "people", "contact", "work"}
# Every page kind carries tags (#3093; owner, 2026-11-19: «所有的内容里面应该都有 tag 吧»). The first three keep the
# line at the end of `## Facts`; the rest have no Facts and keep it directly under the title.
FACT_KINDS = ("people", "orgs", "projects")
TAGGED_KINDS = FACT_KINDS + ("skills", "decisions", "knowledge", "principles")
# Roles every notebook starts with, so a person's commonest tag needs no new word.
ROLES = ("student", "tutor", "lecturer", "colleague", "client", "investor", "partner", "supplier",
         "candidate", "recruiter", "mentor", "founder", "advisor")
VOCABULARY = "tags.json"
LINE = re.compile(r"(?m)^- Tags:[ \t]*(.*)$")
CITE = re.compile(r"\[(W?\d+)\]")
SLUG = re.compile(r"[^\W_](?:[\w-]{0,38}[^\W_])?")


def normalise(text: str) -> str:
    """`Capstone 9900` -> `capstone-9900`; `tag:COMP9900` -> `comp9900`. The session rule."""
    text = re.sub(r"^tag:", "", str(text).strip().lower())
    slug = re.sub(r"-+", "-", re.sub(r"[\s_]+", "-", re.sub(r"[^\w\s-]", "", text))).strip("-")
    return next((key for key, label in PRIVACY_LABELS.items() if label == slug), slug)


def parse_line(value: str) -> list[dict]:
    """`9900 [3], student` -> [{"tag": "9900", "citation": "3"}, {"tag": "student", "citation": ""}]."""
    rows = []
    for part in value.split(","):
        cites = CITE.findall(part)
        slug = normalise(CITE.sub("", part))
        if slug and slug.casefold() != "unknown" and slug not in [row["tag"] for row in rows]:
            rows.append({"tag": slug, "citation": cites[0] if cites else ""})
    return rows


def page_tags(text: str) -> list[str]:
    """The slugs on a page, in page order; [] when it has no Tags line."""
    match = LINE.search(text)
    return [row["tag"] for row in parse_line(match[1])] if match else []


# Where the owner reaches a person is a tag on them (#3687; owner, 2026-12-09: «来源应该合并到 tag 里面»), not a second
# filter: People's chips and `tag:` search treat WeChat and Mail like any other tag. Derived at snapshot time, never
# written to a page, and kept out of the graph (every person would hang off two hubs).
CHANNELS = {"mail": "Mail", "wechat": "WeChat"}
# The reader's own rule (facts().email): an address anywhere on the page.
ADDRESS = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def channel_tags(records: list[dict], chat: dict, idle) -> dict:
    """Add `mail` / `wechat` to each person record's tags; {slug: people carrying it}. A page reaches the person by
    mail when it has an address or mail counts, by WeChat when the night saw a chat or it is an address-book friend."""
    counts = Counter()
    for record in records:
        if record["category"] != "people":
            continue
        reached = {"mail": bool(ADDRESS.search(record["text"]) or (record.get("mail") or {}).get("mails")),
                   "wechat": record["path"] in chat or record["path"] in idle}
        for slug in CHANNELS:
            if reached[slug]:
                record["tags"] = [*record["tags"], slug] if slug not in record["tags"] else record["tags"]
                counts[slug] += 1
    return dict(counts)


def format_line(rows: list[dict]) -> str:
    return "- Tags: " + ", ".join(row["tag"] + (f" [{row['citation']}]" if row.get("citation") else "") for row in rows)


def without_tags(text: str) -> str:
    """The page as it would be with no Tags line: what a page is hashed by."""
    return LINE.sub("", text).replace("\n\n\n", "\n\n") if LINE.search(text) else text


def with_tags(text: str, rows: list[dict]) -> str:
    """The page with its Tags line set to `rows` (none: no line): at the end of `## Facts`, or directly under the
    title on a page with no Facts (decisions, knowledge, principles, skills)."""
    under_title = re.search(r"\A# [^\n]*\n\n- Tags:[^\n]*\n\n", text)
    text = text[:under_title.start()] + text[under_title.start():under_title.end()].rsplit("\n- Tags:", 1)[0] + "\n" + text[under_title.end():] \
        if under_title else re.sub(r"(?m)^- Tags:[^\n]*\n?", "", text)
    if not rows:
        return text
    facts = re.search(r"(?m)^## Facts[ \t]*\n", text)
    if not facts:
        title = re.match(r"# [^\n]*\n", text)
        if not title:
            raise ValueError("A page needs a title or a ## Facts section to hold its Tags line")
        rest = text[title.end():].lstrip("\n")
        return text[:title.end()] + "\n" + format_line(rows) + "\n\n" + rest
    following = re.search(r"(?m)^#{1,2} ", text[facts.end():])
    end = facts.end() + following.start() if following else len(text)
    body = text[facts.end():end].rstrip("\n")
    return text[:facts.end()] + (body + "\n" if body else "") + format_line(rows) + "\n" + (
        "\n" + text[end:] if following else "")


def only_tags_changed(before: str, after: str) -> bool:
    """True when the two pages differ in their Tags line alone (blank lines around it aside)."""
    def bare(text):
        return re.sub(r"\n{2,}", "\n\n", without_tags(text)).strip()
    return bare(before) == bare(after)


def _saved(root) -> dict:
    return read_json(state_path(root, VOCABULARY), {}).get("tags", {})


def save(root, entries: dict) -> None:
    write_json(state_path(root, VOCABULARY), {"tags": {slug: {key: entry[key] for key in ("label", "kind", "aliases")}
                                                       for slug, entry in sorted(entries.items())}})


def organisations(root) -> dict:
    """Every organisation page is a tag, {slug: {label, kind, aliases}}.

    The notebook keeps courses and teams as organisation pages too (`- Kind: course`,
    `- Kind: team`, titled `9900` and `9900-F13F-CAKE`, file names with a hash): those are
    course and team tags named by their title. Any other is an organisation named by its
    file name. The file name is always an alias, so a link to the page finds its tag."""
    from pathlib import PurePosixPath
    from .files import Notebook
    book, found = Notebook(root), {}
    for record in book.list("orgs"):
        text, stem = book.read(record), normalise(PurePosixPath(record).stem)
        title = text.partition("\n")[0].lstrip("# ").strip()
        kind = re.search(r"(?m)^- Kind:[ \t]*(\w+)", text)
        unit = kind[1] if kind and kind[1] in ("course", "team") else ""
        slug = normalise(title) if unit and normalise(title) else stem
        found[slug] = {"label": title or stem, "kind": unit or "organisation",
                       "aliases": [stem] if stem != slug else []}
    return found


def org_links(text: str) -> list[str]:
    """The organisation pages a page's Facts link to, as file-name slugs (Markdown or [[wiki]] links)."""
    facts = re.search(r"(?ms)^## Facts[ \t]*\n(.*?)(?=^#{1,2} |\Z)", text)
    found = re.findall(r"(?:\]\(|\[\[)(?:\.\./)?orgs/([^)\]#\s/]+)\.md", facts[1] if facts else "")
    return list(dict.fromkeys(normalise(stem) for stem in found))


def entries(root) -> dict:
    """tags.json, every organisation page, the starter roles, and session tags read as topics
    (sessions are not rewritten)."""
    found = {slug: {"label": entry.get("label") or slug, "kind": entry.get("kind", "topic"),
                    "aliases": list(entry.get("aliases", []))} for slug, entry in _saved(root).items()}
    for slug in ROLES:
        found.setdefault(slug, {"label": slug, "kind": "role", "aliases": []})
    for slug, entry in organisations(root).items():
        kept = [alias for alias in found.get(slug, {}).get("aliases", []) if alias not in entry["aliases"]]
        found[slug] = {**entry, "aliases": entry["aliases"] + kept}
    for slug in read_json(state_path(root, "session-tags.json"), {}):
        slug = normalise(slug)
        if slug and resolve(found, slug) is None:
            found[slug] = {"label": slug, "kind": "topic", "aliases": []}
    found.update({slug: {"label": label, "kind": "privacy", "aliases": []}
                  for slug, label in PRIVACY_LABELS.items()})
    return found


def counts(texts) -> Counter:
    return Counter(tag for text in texts for tag in page_tags(text))


# One page build reads the notebook and writes none of it. Tag nodes asked for the whole-notebook tag scans once
# per tag page, each reading every page: with every WeChat friend on a page (~1.8k people, #3347) that doubled the
# build. `held` keeps each scan's answer for one build only, so the long-running Host never serves a stale one.
_LOCAL = threading.local()
# Root spelling -> its resolution, so a build does not resolve it on every page read (#3523).
_RESOLVED: dict = {}


def _held_map() -> dict:
    found = getattr(_LOCAL, "held", None)
    if found is None:
        found = _LOCAL.held = {}
    return found


def _root_key(root) -> str:
    """The store key for one spelling of the notebook root, resolved once (#3523).

    One `co rem status` reads the notebook ~39,000 times, and every read resolved the root
    (realpath syscalls on each parent) only to look this key up. The spelling is stable within
    a run, so the answer is kept; the map is bounded because a Host may name many notebooks.
    """
    text = str(root)
    found = _RESOLVED.get(text)
    if found is None:
        found = str(Path(text).resolve())
        if len(_RESOLVED) >= 64:
            _RESOLVED.clear()
        _RESOLVED[text] = found
    return found


def held_store(root) -> dict | None:
    return _held_map().get(_root_key(root))


def __getattr__(name: str):
    if name == "_HELD":
        return _held_map()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


@contextmanager
def held(root):
    mapping = _held_map()
    key = _root_key(root)
    outer = key in mapping
    mapping.setdefault(key, {})
    try:
        yield
    finally:
        if not outer:
            mapping.pop(key, None)


def once(root, name: str, compute):
    """`compute()`, or inside `held(root)` the answer this build already has."""
    store = held_store(root)
    if store is None:
        return compute()
    if name not in store:
        store[name] = compute()
    return store[name]


def vocabulary(root, records=None) -> dict:
    """Every tag with its count over the pages: {slug: {label, kind, aliases, count}}."""
    if records is None:
        return once(root, "vocabulary", lambda: _vocabulary(root, None))
    return _vocabulary(root, records)


def _vocabulary(root, records) -> dict:
    from .files import Notebook
    if records is None:
        book = Notebook(root)
        records = [{"path": path, "text": book.read(path)} for path in book.list()]
    found, counted = entries(root), counts(record["text"] for record in records)
    for slug in counted:
        found.setdefault(slug, {"label": slug, "kind": "topic", "aliases": []})
    return {slug: {**entry, "count": counted[slug]} for slug, entry in found.items()}


def resolve(vocabulary: dict, text: str):
    """The slug `text` names, through slug, label or alias; None when it names none."""
    wanted = normalise(text)
    if not wanted:
        return None
    if wanted in vocabulary:
        return wanted
    for slug, entry in vocabulary.items():
        if wanted == normalise(entry.get("label", "")) or wanted in map(normalise, entry.get("aliases", [])):
            return slug
    return None


def matching(records: list[dict], vocabulary: dict, query: str) -> list[str]:
    """The records `tag:QUERY` finds, in the order given."""
    slug = resolve(vocabulary, query)
    return [record["path"] for record in records if slug and slug in page_tags(record["text"])]


def item_tags(texts: dict, record: str, text: str) -> list[str]:
    """An open item's tags: its record's, then those of each person and organisation page it links to."""
    linked = re.findall(r"\]\((?:\.\./)?((?:people|orgs)/[^)#\s]+\.md)\)", text)
    found = [tag for path in [record, *linked] for tag in page_tags(texts.get(path, ""))]
    return list(dict.fromkeys(found))


def default_privacy(record: str, text: str) -> set[str]:
    """Defaults are materialised once, so removing a chip is an owner decision."""
    if record.startswith("devices/"):
        return {"sensitive"}
    if record.startswith("orgs/") and re.search(r"(?mi)^\s*[-*]\s*Kind\s*[:：]\s*personal\b", text):
        return {"personal"}
    if record.startswith("projects/"):
        from .project_pages import private
        if private(record, text):
            return {"personal"}
    return set()


def page_privacy(record: str, text: str, *, legacy=False) -> set[str]:
    if record.startswith("bots/"):
        return set()
    values = PRIVACY_LABELS.keys() & page_tags(text)
    values.update(privacy_marks(text.partition("\n")[0]))
    return values | default_privacy(record, text) if legacy else values


def tag_rows(text):
    line = LINE.search(text)
    return parse_line(line[1]) if line else []


def materialise_privacy(record, text, *, defaults):
    title, sep, body = text.partition("\n")
    marks = privacy_marks(title) if title.startswith("# ") else set()
    values = marks | (default_privacy(record, text) if defaults else set())
    if not values or record.startswith("bots/"):
        return text
    rows = tag_rows(text)
    rows.extend({"tag": slug} for slug in sorted(values - set(page_tags(text))))
    title = PRIVATE.sub("", title).rstrip()
    return with_tags(title + (sep or "\n") + body, rows)


def edit_tag(root, record, label, enabled, line=None):
    from .files import Notebook, RemError, maintenance_lock
    with maintenance_lock(root):
        book = Notebook(root)
        text = book.read(record)
        slug = resolve(entries(root), label) or normalise(label)
        if not SLUG.fullmatch(slug):
            raise RemError("Choose a valid tag")
        if line is not None:
            if slug not in PRIVACY_LABELS or not line.strip() or text.splitlines().count(line) != 1:
                raise RemError("Select one current line and a privacy tag")
            cleaned = PRIVATE.sub(lambda m: "" if slug in privacy_marks(m[0]) else m[0], line).rstrip()
            changed = cleaned + (" [#" + slug + "]" if enabled else "")
            text = "\n".join(changed if row == line else row for row in text.split("\n"))
        else:
            if slug in PRIVACY_LABELS and record.startswith("bots/"):
                raise RemError("Tag a line inside the Bot")
            if slug in PRIVACY_LABELS:
                migrate_privacy(root)
                text = book.read(record)
            rows = [row for row in tag_rows(text) if row["tag"] != slug]
            if enabled:
                rows.append({"tag": slug})
            text = with_tags(text, rows)
        book.write(record, text)
        return {"tags": page_tags(text), "text": book.read(record)}


PRIVACY_MIGRATION = "privacy-tags-v1.json"


def migrated(root):
    return state_path(root, PRIVACY_MIGRATION).is_file()


def migrate_privacy(root):
    """Run under the notebook maintenance lock. Journal originals before the first write."""
    from .files import Notebook, RemError
    path = state_path(root, PRIVACY_MIGRATION)
    pending = path.with_suffix(".pending.json")
    journal = read_json(pending, {})
    if path.exists():
        return []
    book = Notebook(root)
    if not journal:
        originals = {}
        for record in book.list():
            before = book.read(record)
            if materialise_privacy(record, before, defaults=True) != before:
                originals[record] = before
        journal = {"originals": originals}
        write_json(pending, journal)
    changed = []
    for record, before in journal["originals"].items():
        after = materialise_privacy(record, before, defaults=True)
        if book.read(record) not in (before, after):
            raise RemError(f"{record} changed during privacy migration; reconcile its edits first")
        if book.write(record, after, migrating_privacy=True):
            changed.append(record)
    pending.replace(path)
    return changed


def undo_privacy_migration(root):
    from .files import Notebook, RemError
    path = state_path(root, PRIVACY_MIGRATION)
    originals = read_json(path, {}).get("originals", {})
    book = Notebook(root)
    for record, before in originals.items():
        if not book.exists(record) or book.read(record) not in (before, materialise_privacy(record, before, defaults=True)):
            raise RemError(f"{record} changed after privacy migration; keep or reconcile its edits first")
    changed = [record for record, before in originals.items() if book.write(record, before, migrating_privacy=True)]
    path.unlink(missing_ok=True)
    return changed
