"""Fold one page into another without losing what either said (#1974).

The map used to make a page per installed skill copy and a page per worktree,
so one skill was three pages and one repository two. When the map now finds
several pages for one thing, it keeps the one with the most written content and
folds the others into it:

- every written line of the other page goes into the same section of the kept
  one, its citations renumbered after the kept page's own;
- the other page moves to `.state/archived/` -- moved, never deleted, the same
  place `map._archive_stale` puts pages an earlier map made;
- its record becomes an alias in `.state/aliases.json`, links to it in other
  pages are rewritten, and `Notebook.path` answers the old name with the kept
  page, so a command or link given the old name still opens something;
- `.state/merge-undo/` keeps what `undo_merge` needs to take a people merge back.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from .files import Notebook, RemError, archive_path, read_json, state_path, write_json
from .page_review import prose
from .source import ABSOLUTE_PATH

ALIASES = "aliases.json"
PLACEHOLDER = re.compile(r"^(?:- )?Unknown\b")
CITE = re.compile(r"\[(W?)(\d+)\](?!\()")
# Blocks the map writes and rewrites itself: never merged as content.
# `wiki-` is the same block from before co wiki became co rem (#1932).
GENERATED = re.compile(r"<!-- ((?:rem|wiki)-[a-z-]+) -->\n.*?<!-- /\1 -->\n?", re.S)
# Blocks a later pass manages as a whole: carried over when the kept page has none.
CARRIED = re.compile(r"<!-- rem-skill-runs:start -->.*?<!-- rem-skill-runs:end -->", re.S)
# Lines the map writes on every page it makes; a copy of them says nothing new.
MAP_LINES = re.compile(r"^- (?:File|Discovery|Status|Sessions|First seen|Last seen|Worktrees|Skill metadata): ")


def aliases(root: Path) -> dict:
    """Old record -> the record it was merged into."""
    return _table(root)[0]


def resolve(root: Path, record: str) -> str:
    """The page an old record now lives in, following merges of merges."""
    return _follow(_table(root)[0], record)


def records_for(root: Path, record: str) -> set:
    """This record and every old record merged into it, from one table read (#3523)."""
    return {record, *_table(root)[1].get(record, ())}


def _follow(table: dict, record: str) -> str:
    """The page a record lives in, following merges of merges."""
    seen = set()
    while record in table and record not in seen:
        seen.add(record)
        record = table[record]["into"]
    return record


# The table and its reverse index, per notebook, re-read only when aliases.json changes.
_TABLES: dict = {}


def _table(root: Path) -> tuple[dict, dict]:
    """(`aliases.json`, {page: the old records merged into it}), one stat per call after the first.

    A round asked for this table once per alias of every person and re-read the file each
    time: 377,864 reads, 155 s of a `co rem next` that should take seconds (#3523). The file
    is small, and every write of it is atomic, so its own mtime and size answer "still the
    table I have". The reverse index is why `last_activity` scans no aliases per page.
    """
    key = str(root)
    kept = _TABLES.get(key)
    try:
        if kept is None:
            if len(_TABLES) >= 32:  # a Host may name many notebooks; keep the map small
                _TABLES.clear()
            kept = _TABLES[key] = {"path": state_path(root, ALIASES), "stamp": None,
                                   "table": {}, "reverse": {}}
        info = kept["path"].stat()
    except (OSError, RemError):
        return {}, {}
    stamp = (info.st_mtime_ns, info.st_size)
    if kept["stamp"] != stamp:
        table = read_json(kept["path"], {})
        reverse = {}
        for old in table:
            reverse.setdefault(_follow(table, old), set()).add(old)
        kept.update(stamp=stamp, table=table, reverse=reverse)
    return kept["table"], kept["reverse"]


def mapped_only(page: str) -> bool:
    """Nothing but map output: the status line still says nobody investigated or wrote it."""
    status = next((line for line in page.splitlines() if line.startswith("Investigation:")), "")
    return "not investigated yet" in status


def weight(page: str) -> tuple:
    """How much a page holds that a person or a model wrote: an investigated page
    always outweighs a mapped one, then more written lines outweigh fewer."""
    written = sum(1 for heading, body in sections(page)[1] if heading not in ("Paths", "Source", "Sources")
                  for line in body.splitlines() if _meaningful(line))
    return (not mapped_only(page), written)


def sections(page: str) -> tuple[str, list[tuple[str, str]], list[str]]:
    """(text before the first section, [(heading, body)], status lines). Headings
    inside fenced examples are text, and the runner's status line is kept apart."""
    status = re.findall(r"^Investigation:.*$", page, re.M)
    text = re.sub(r"^Investigation:.*\n?", "", page, flags=re.M)
    matches = list(re.finditer(r"^## (.+)$", prose(text), re.M))
    head = text[:matches[0].start()] if matches else text
    parts = []
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        parts.append((match[1].strip(), text[match.end():end].strip("\n")))
    return head, parts, status


def render(head: str, parts: list[tuple[str, str]], status: list[str]) -> str:
    blocks = [head.rstrip()] + [f"## {heading}\n{body}".rstrip() for heading, body in parts]
    return "\n\n".join(block for block in blocks if block) + "\n" + ("\n" + "\n".join(status) + "\n" if status else "")


def strip_generated(page: str) -> str:
    """The page without the blocks the map writes itself. Markers are found in
    the visible text only: a pasted SKILL.md may quote them inside its fence."""
    visible = prose(page) + page[len(prose(page)):]
    for match in reversed(list(GENERATED.finditer(visible))):
        page = page[:match.start()] + page[match.end():]
    return page


def _meaningful(line: str) -> bool:
    stripped = line.strip()
    return bool(stripped) and not PLACEHOLDER.match(stripped) and stripped != "- (none yet)" \
        and not MAP_LINES.match(stripped)


def _bare(line: str) -> str:
    return CITE.sub("", line).strip()


def _renumber(text: str, offset: dict) -> str:
    return CITE.sub(lambda m: f"[{m[1]}{int(m[2]) + offset[m[1]]}]", text)


def _merged(kept: str, other: str) -> tuple[str, int]:
    """(merged page, lines added outside Paths and Sources)."""
    # Keep map-owned blocks verbatim and out of section/citation merging.
    blocks = [(m.start(), m.end(), kept[m.start():m.end()]) for m in GENERATED.finditer(prose(kept))]
    for i, (start, end, _) in reversed(list(enumerate(blocks))):
        kept = kept[:start] + f"<!-- kept-generated-{i} -->\n" + kept[end:]
    other = strip_generated(other)
    carried = CARRIED.search(other)
    other = CARRIED.sub("", other)
    head, parts, status = sections(kept)
    _, theirs, _ = sections(other)
    offset = {"": 0, "W": 0}
    for _, body in parts:
        for match in CITE.finditer(body):
            offset[match[1]] = max(offset[match[1]], int(match[2]))
    index = {heading: i for i, (heading, _) in enumerate(parts)}
    used, added = set(), 0
    # Sources last: a definition is carried only for a citation a carried line uses.
    for heading, body in sorted(theirs, key=lambda part: part[0] == "Sources"):
        lines = [_renumber(line, offset) for line in body.splitlines() if _meaningful(line)]
        if heading == "Paths":
            lines = [line for line in lines if re.match("- " + ABSOLUTE_PATH, line)]
        if heading == "Sources":
            defined = [(re.match(r"^\s*(?:- )?\[(W?\d+)\]", line), line) for line in lines]
            lines = [line for match, line in defined if not match or match[1] in used]
        if heading not in index:
            if lines:
                at = index.get("Sources", len(parts))
                parts.insert(at, (heading, "\n".join(lines)))
                index = {h: i for i, (h, _) in enumerate(parts)}
                used |= {m[1] + m[2] for line in lines for m in CITE.finditer(line)}
                added += len(lines) if heading not in ("Paths", "Sources") else 0
            continue
        current = parts[index[heading]][1]
        known = set(current.splitlines()) if heading == "Sources" else {_bare(line) for line in current.splitlines()}
        new = [line for line in lines if (line if heading == "Sources" else _bare(line)) not in known]
        if not new:
            continue
        used |= {m[1] + m[2] for line in new for m in CITE.finditer(line)}
        added += len(new) if heading not in ("Paths", "Sources") else 0
        mine = current.splitlines()
        if not any(_meaningful(line) or MAP_LINES.match(line.strip()) for line in mine):
            body = new  # the kept section said only Unknown
        elif heading == "Paths":  # folders first, then the map's counts
            last = max((i for i, line in enumerate(mine) if re.match("- " + ABSOLUTE_PATH, line)), default=-1)
            body = mine[:last + 1] + new + mine[last + 1:]
        else:
            # A restored generated block may open another section. Keep the
            # imported lines under this heading, before any such block.
            at = next((i for i, line in enumerate(mine) if line.startswith("<!-- kept-generated-")), len(mine))
            body = mine[:at] + new + mine[at:]
        parts[index[heading]] = (heading, "\n".join(body))
    page = render(head, parts, status)
    if carried and "<!-- rem-skill-runs:start -->" not in page:
        at = page.find("\nInvestigation:")
        at = at if at >= 0 else len(page)
        page = page[:at].rstrip() + "\n\n" + carried[0] + "\n" + page[at:]
        added += 1
    for i, (_, _, block) in enumerate(blocks):
        page = page.replace(f"<!-- kept-generated-{i} -->\n", block, 1)
    return page, added


def _note(page: str, old: str, day: str) -> str:
    """The kept page's status line records the merge, without claiming an investigation."""
    stamp = f"merged {day} ({Path(old).stem})"
    lines = page.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("Investigation:"):
            if " · not investigated yet" in line:
                lines[i] = line.replace(" · not investigated yet", f" · {stamp} · not investigated yet")
            else:
                lines[i] = f"{line} · {stamp}"
            return "\n".join(lines) + "\n"
    return page


def prepare_merge(notebook: Notebook, kept: str, old: str, reason: str) -> dict:
    """Fix every postimage before the first write so a native merge can resume."""
    from .service import notebook_today
    day = notebook_today(notebook.root).isoformat()
    theirs, ours = notebook.read(old), notebook.read(kept)
    page, added = _merged(ours, theirs)
    page = _one_line_per_fact(page)
    if added:
        page = _note(page, old, day)
    if kept.startswith("people/"):
        from . import people_basics, store
        store.refresh(notebook.root)
        addresses = people_basics.own_addresses(notebook, kept, page, excluding={old}).get(kept, set())
        page = people_basics.fill(notebook, kept, page, addresses=addresses)
    table = aliases(notebook.root)
    repointed = [record for record, entry in table.items() if entry["into"] == old]
    for record in repointed:
        table[record]["into"] = kept
    table[old] = {"into": kept, "reason": reason, "date": day,
                  "archived": archive_path(notebook.root, old, new=True).relative_to(notebook.root).as_posix()}
    relinked, lines = {}, {}
    for record in notebook.list():
        if record == old:
            continue
        text = page if record == kept else notebook.read(record)
        updated = _relinked_text(record, text, old, kept)
        if updated != text:
            relinked[record] = updated
            if record != kept:
                after = updated.split("\n")
                counts = Counter(after)
                lines[record] = [[new, was, i, counts[new]] for i, (new, was) in
                                 enumerate(zip(after, text.split("\n"))) if new != was]
    undo = {"kept": kept, "before": notebook.saved(kept), "repointed": repointed, "lines": lines}
    return {"kept": kept, "old": old, "page": page, "aliases": table,
            "relinked": relinked, "reason": reason, "lines_merged": added, "undo": undo}


def promote_merge(notebook: Notebook, plan: dict) -> dict:
    root, kept, old = notebook.root, plan["kept"], plan["old"]
    undo = plan.get("undo")  # a plan saved before 1.9.9 has none
    if not notebook.exists(kept) or notebook.read(kept) != plan["page"]:
        notebook.write(kept, plan["page"])
    if old.startswith("projects/"):
        from .project_material import adopt
        adopt(root, old, kept)
    if notebook.exists(old):
        notebook.archive(old, root / plan["aliases"][old]["archived"])
    write_json(state_path(root, ALIASES), plan["aliases"])
    for record, text in plan["relinked"].items():
        notebook.write(record, text)
    if kept.startswith("people/"):
        from .store import refresh
        if undo:
            digests = {name: notebook.digest(name) for name in undo["lines"]}
            write_json(_undo_file(root, old), {**undo, "after": notebook.digest(kept), "digests": digests})
        refresh(root)
    return {"from": old, "into": kept, "reason": plan["reason"],
            "lines_merged": plan["lines_merged"], "relinked": list(plan["relinked"])}


def _undo_file(root: Path, old: str) -> Path:
    return state_path(root, f"merge-undo/{old}.json")


def undo_merge(notebook: Notebook, old: str) -> dict:
    """Take back the merge that archived people page `old` (#2826); caller holds the lock.

    The archived page returns byte for byte and its alias goes. The kept page returns to its
    earlier text only if nothing wrote to it since: later work is never thrown away.
    """
    root = notebook.root
    table = read_json(state_path(root, ALIASES), {})  # our own copy: `aliases` hands out the cached one
    if old not in table:
        raise RemError(f"{old} was not merged into another page; there is nothing to undo")
    archived = root / table[old]["archived"]
    if not old.startswith("people/"):
        raise RemError(f"Only people merges can be undone: the next map would merge {old} again. "
                       f"Its text is in {table[old]['archived']}")
    if not archived.is_file():
        raise RemError(f"The archived page is missing: {table[old]['archived']}")
    text = archived.read_bytes().decode("utf-8")
    # The same text is an undo that was cut short: the alias goes last, so running it again finishes it.
    if notebook.exists(old) and notebook.saved(old) != text:
        raise RemError(f"{old} exists again as a page of its own; its archived text is in {table[old]['archived']}")
    kept, undo = table[old]["into"], read_json(_undo_file(root, old), {})
    notebook.restore(old, text)
    if undo and undo["kept"] == kept and notebook.digest(kept) == undo["after"]:
        notebook.restore(kept, undo["before"])
    kept_restored = bool(undo) and notebook.saved(kept) == undo["before"]
    relinked, unknown = [], not undo
    for record, lines in undo.get("lines", {}).items():
        changed, uncertain = _put_lines_back(notebook, record, lines, undo.get("digests", {}).get(record))
        if changed:
            relinked.append(record)
        unknown |= uncertain
    del table[old]
    for record in undo.get("repointed", []):
        if record in table and table[record]["into"] == kept:
            table[record]["into"] = old
    from .same_person import keep_apart
    from .store import refresh
    keep_apart(root, old, kept)
    write_json(state_path(root, ALIASES), table)
    refresh(root)
    return {"restored": old, "kept": kept, "kept_restored": kept_restored, "relinked": relinked,
            "links_unknown": unknown}


def _put_lines_back(notebook: Notebook, record: str, lines: list, digest: str | None) -> tuple[bool, bool]:
    """Trust saved positions only on the untouched page. Never guess between equal lines."""
    if digest is None or not notebook.exists(record):
        return False, True
    page = notebook.read(record).split("\n")
    unchanged = notebook.digest(record) == digest
    counts = Counter(page)
    uncertain = False
    for new, was, *position in lines:
        if len(position) != 2:
            uncertain = True
        elif unchanged:
            index = position[0]
            if index < len(page) and page[index] == new:
                page[index] = was
            else:
                uncertain = True
        elif counts[new] == 1 and position[1] == 1:
            page[page.index(new)] = was
        elif counts[new]:
            uncertain = True
    return notebook.write(record, "\n".join(page)), uncertain


def merge_into(notebook: Notebook, kept: str, old: str, reason: str) -> dict:
    """Fold page `old` into page `kept`; caller holds the lock."""
    return promote_merge(notebook, prepare_merge(notebook, kept, old, reason))


FACT = re.compile(r"^- ([^:\n]+): (.*)$")


def _one_line_per_fact(page: str) -> str:
    """Facts both pages had become one line each: `Email: a; b`, not two Email lines (#2724).

    Values join in order, a value already there is not repeated, and Unknown
    gives way to anything known."""
    match = re.search(r"(?ms)^## Facts\n(.*?)(?=^## |\Z)", page)
    if not match:
        return page
    lines, at = [], {}
    for line in match[1].splitlines():
        fact = FACT.match(line)
        if not fact or fact[1] not in at:
            if fact:
                at[fact[1]] = len(lines)
            lines.append(line)
            continue
        values = _values(FACT.match(lines[at[fact[1]]])[2])
        seen = {CITE.sub("", value).strip().casefold() for value in values}
        values += [value for value in _values(fact[2]) if CITE.sub("", value).strip().casefold() not in seen]
        known = [value for value in values if not PLACEHOLDER.match(value)]
        lines[at[fact[1]]] = f"- {fact[1]}: " + "; ".join(known or values[:1])
    body = "\n".join(lines) + ("\n" if match[1].endswith("\n") else "")
    return page[:match.start(1)] + body + page[match.end(1):]


def _values(text: str) -> list[str]:
    """Values split on ";". A comma splits only a run of addresses, as the map writes
    Email lines: "Sydney, Australia [1]" is one value."""
    values = []
    for value in (value.strip() for value in text.split(";")):
        parts = [part.strip() for part in value.split(",")]
        values += parts if len(parts) > 1 and all("@" in part for part in parts) else [value] if value else []
    return values


def _relinked_text(record: str, text: str, old: str, new: str) -> str:
    pattern = re.compile(r"(\]\((?:\.\./)*|\]\(\./)" + re.escape(old) + r"\)")
    same_dir = re.compile(r"\]\(\./" + re.escape(Path(old).name) + r"\)")
    updated = pattern.sub(lambda m: m[1] + new + ")", text)
    if Path(record).parent == Path(old).parent and Path(new).parent == Path(old).parent:
        updated = same_dir.sub(f"](./{Path(new).name})", updated)
    return updated


def _relink(notebook: Notebook, old: str, new: str) -> list[str]:
    changed = []
    for record in notebook.list():
        text = notebook.read(record)
        updated = _relinked_text(record, text, old, new)
        if updated != text:
            notebook.write(record, updated)
            changed.append(record)
    return changed


IDENTITY_LINES = ("- email:", "- handles:", "- also known as:")


def _identity(page: str) -> tuple[str, set[str], set[str]]:
    """The page's title, the addresses on its identity lines, and the other names they give."""
    from .files import EMAIL, split_handles
    title = next((line[2:].strip() for line in page.splitlines() if line.startswith("# ")), "")
    lines = [line for line in page.splitlines()[:40] if line.casefold().startswith(IDENTITY_LINES)]
    addresses = {address.casefold() for line in lines for address in EMAIL.findall(line)}
    names = {re.sub(r"\s*\(.*", "", handle).strip().casefold() for line in lines
             if not line.casefold().startswith("- email:")
             for handle in split_handles(line.split(":", 1)[1]) if "@" not in handle}
    return title, addresses, names


def _distinctive(name: str) -> bool:
    """A full name or one not in Latin script: a first name alone ("Colin") is many people."""
    return len(name.split()) >= 2 or (len(name) >= 2 and not name.isascii())


def _why(a: tuple, b: tuple) -> str:
    """Why page `a` is probably the person on page `b`, or ''."""
    (title, addresses, names), (other, others, _) = a, b
    shared = sorted(addresses & others)
    if shared:
        return f"both list {', '.join(shared)}"
    if other.casefold() in names and _distinctive(other):
        return f"{title} is also known as {other}"
    local = {re.sub(r"[\d._-]+$", "", address.split("@")[0]): address for address in others}
    own = set(title.casefold().split())   # "Colin" on Colin Drake's page is his first name, not a handle
    handle = next((name for name in sorted(names) if len(name) >= 4 and name in local and name not in own), "")
    return f"{title} lists the handle {handle}, as in {local[handle]}" if handle else ""


def likely_pairs(notebook: Notebook) -> list[dict]:
    """People pages that are probably one person, with the evidence; never merged here (#2349).

    A real first run gave Corin two pages on one Gmail, Zia Tanaka and 子亚 one
    shared address, and Kim Fenwick the handle of linmu0507@example.com. Names
    alone are not evidence enough to merge, so the owner confirms each with
    `co rem merge KEPT OTHER`; the page with more written is the one to keep.
    """
    pages = {record: notebook.read(record) for record in notebook.list("people")}
    known = {record: _identity(page) for record, page in pages.items()}
    records = sorted(pages)
    pairs = []
    for index, a in enumerate(records):
        for b in records[index + 1:]:
            why = _why(known[a], known[b]) or _why(known[b], known[a])
            if why:
                kept, other = (a, b) if weight(pages[a]) >= weight(pages[b]) else (b, a)
                pairs.append({"kept": kept, "other": other, "why": why})
    return pairs
