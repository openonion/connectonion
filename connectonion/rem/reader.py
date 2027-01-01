"""Disposable notebook reader: Today first, full records on demand.

File snapshots carry inert JSON for offline navigation. The live shell defers
that same full snapshot to an authenticated sibling endpoint.
"""

import base64
from functools import lru_cache
import gzip
import hashlib
import html
import json
import os
import posixpath
import re
import stat
import subprocess
import sys
import tempfile
import time
import webbrowser
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import STAGE_LEVELS
from . import bots
from .files import CATEGORIES, MAP_DAYS, Notebook, RemError, read_json, state_path
from .reader_template import ReaderTemplatePath
from .service import run_logs, seen_outcome, status, subscriptions

TEMPLATE: Path = ReaderTemplatePath(Path(__file__).with_name("reader.html"))
PLACEHOLDER = "/*__REM_DATA__*/null"
SHARED_PAGE = "shared.html"
# The owner's own page for O Chat on another device (#3573): his snapshot (Agenda, calendar, to-dos), compact,
# without the localhost link and its token. SHARED_PAGE stays the redacted page for other people (#3435).
REMOTE_PAGE = "remote.html"
# The graph's layout and zoom, pinned and inlined so the page never fetches a script.
D3 = Path(__file__).with_name("vendor") / "d3-7.9.0.min.js"
# The 3D knowledge graph (#3309): three.js + d3-force-3d, one pinned UMD build (1.4 MB). It is not inlined: the
# Host serves it at GRAPH_3D_URL and the live reader loads it the first time the graph opens in 3D, so the page,
# the offline snapshot and the phone never carry it. Licences: vendor/3d-force-graph-1.80.2.LICENSES.md.
GRAPH_3D = Path(__file__).with_name("vendor") / "3d-force-graph-1.80.2.min.js"
GRAPH_3D_URL = f"/rem/vendor/{GRAPH_3D.name}"
BARE_DOMAIN = re.compile(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+")



def source_labels(root: Path, records: list[dict], contexts: dict) -> dict[str, dict]:
    """A repository file's name for every cited project source whose excerpt had no room in the snapshot (#3165).

    Only the retained packet's origin is read, never its text, so the list stays a few kilobytes on any notebook."""
    from .files import read_json, state_path
    from .reader_model import SOURCE
    labels = {}
    for record in records:
        for _, source in SOURCE.findall(record.get("text", "")):
            if source in labels or source in contexts or not re.fullmatch(r"project-source:[0-9a-f]{64}", source):
                continue
            origin = read_json(state_path(root, "project-sources/" + source.split(":")[1] + ".json"), {}).get("origin", "")
            if isinstance(origin, str) and origin:
                labels[source] = {"origin": origin}
    return labels

def _policy_changes(root: Path):
    from .policy_view import night_changes
    return night_changes(root)


def _public_projects(root: Path) -> list[dict]:
    from .policy_view import public_projects
    return public_projects(root)


def _services(root: Path) -> list[dict]:
    from .policy_view import services
    return services(root)


def _title(record: str, text: str) -> str:
    """The page's heading, else an alias that names one thing, else the file's readable stem.

    A topic stub headed "The draft" was the top knowledge node; a bare "#" showed the path.
    """
    from .reader_model import PRIVATE
    from .topic_map import generic_name, topic_aliases
    stem = Path(record).stem.replace("-", " ")
    heading = next((line[2:].strip() for line in text.splitlines() if line.startswith("# ")), "")
    names = [heading, *topic_aliases(text), stem]
    return next((name for name in names if not generic_name(PRIVATE.sub("", name))), heading or stem)


def _org_name(domain: str, text: str, people: frozenset[str] = frozenset()) -> str:
    """Find the organisation's name in the page itself: a capitalised spelling of the first
    domain label ("Stone Field"), else a name the label shortens ("University of Brightlane").

    A shortened name is a guess, so it must look like an institution's name: two capitalised
    words joined by of/for/de/the, each giving two letters or more, and the only such name that
    fits. "Microsoft" for micro.example or "Team Coordination" for teamco.example was unrelated
    prose. A person's name (`people`, folded) is never a shortened org name; a full spelling
    may be one (a founder-named org).
    """
    body = re.sub(r"^## Sources[ \t]*\n.*?(?=^## |\Z)", "", text, flags=re.I | re.M | re.S)
    body = re.sub(r"^#[ \t]+.*$", "", body, flags=re.M)
    label = re.sub(r"[^a-z]", "", domain.split(".")[0])
    tokens = list(re.finditer(r"(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9]*(?:[’']s)?(?![A-Za-z0-9])", body))
    spelled, shortened = Counter(), Counter()
    for start, first in enumerate(tokens):
        if not first.group()[0].isupper():
            continue
        words, end = [], first.start()
        for token in tokens[start:start + 7]:
            word = re.sub(r"[’']s$", "", token.group())
            if words and not body[end:token.start()].isspace() or not word[0].isupper() and word not in ORG_JOINERS:
                break
            words.append(word)
            end = token.end()
            capitals = [re.sub(r"[^a-z]", "", w.lower()) for w in words if w[0].isupper()]
            if len(capitals) > 4:
                break
            if not word[0].isupper():
                continue
            if len(capitals) == len(words) and "".join(capitals) == label:
                spelled[" ".join(words)] += 1
            elif 1 < len(capitals) < len(words) and _shortens(label, capitals):
                shortened[" ".join(words)] += 1
    if spelled:
        return spelled.most_common(1)[0][0]
    # One fitting name is the answer; two that both fit ("University of Brightlane" and "of
    # Brightwater" for unibright) is a guess either way.
    fits = [name for name in shortened if name.casefold() not in people]
    return fits[0] if len(fits) == 1 else ""


# Lowercase words a long name keeps between its capitals; "and" joins two names, not one.
ORG_JOINERS = ("of", "the", "for", "de")


def _shortens(label: str, words: list[str]) -> bool:
    """`label` is a prefix of two letters or more of every word, in order: unibright <- University of Brightlane."""
    if not words:
        return not label
    return any(label.startswith(words[0][:n]) and _shortens(label[n:], words[1:])
               for n in range(2, min(len(words[0]), len(label)) + 1))


def _org_company_name(path: str, records: list[dict]) -> str:
    """People's Company facts can name an organisation whose own prose does not."""
    names = Counter()
    for person in records:
        if person["category"] != "people":
            continue
        for fact in re.findall(r"^-[ \t]+Company:[ \t]*(.+)$", person["text"], re.M):
            for name, link in re.findall(r"\[([^\]]+)\]\(([^)#]+)", fact):
                linked = posixpath.normpath(posixpath.join(posixpath.dirname(person["path"]), link))
                if linked == path and not BARE_DOMAIN.fullmatch(name.lower()):
                    names[name.strip()] += 1
    return names.most_common(1)[0][0] if names else ""


def mail_facts(root: Path) -> dict:
    """{record: {mails, sent, received, first, last}} from the map's correspondent rows.

    The People table's mail columns. One adapter on purpose: when the notebook
    keeps its facts in an index (#2067) this reads that instead, and the page
    does not change. A person seen under several addresses is summed.
    """
    from .files import read_json, state_path
    facts = {}
    for row in read_json(state_path(root, "map.json"), {}).get("people", []):
        if not isinstance(row, dict) or not row.get("record") or not row.get("address"):
            continue
        fact = facts.setdefault(row["record"], {"mails": 0, "sent": 0, "received": 0, "first": "", "last": ""})
        for key in ("mails", "sent", "received"):
            fact[key] += row.get(key) if type(row.get(key)) is int else 0
        first, last = str(row.get("first") or ""), str(row.get("last") or "")
        fact["first"] = min(filter(None, (fact["first"], first)), default="")
        fact["last"] = max(fact["last"], last)
    return facts


def index_rows(root: Path) -> dict:
    """{record: row} from the notebook's index (#2067) once it exists; {} before.

    The People sheet reads these columns first and falls back to the page's own
    fields and the map's mail counts. A notebook with no index yet (or a co rem
    without the store) gets the fallback, never an error; a corrupt index raises,
    naming the command that rebuilds it.
    """
    try:
        from .store import people_table
    except ImportError:
        return {}
    return {row["record"]: row for row in people_table(root, include_unlisted=True) or []}


def contact_candidates(root: Path) -> tuple[list[dict], dict]:
    """Mail correspondents without a memory page, plus honest scan coverage.

    The map intentionally omits one-off addresses from Markdown pages. They
    must still be findable, without pretending a header established a person.
    Subjects and message bodies never enter the reader's directory.
    """
    from .census import assistant_contact, assistant_orgs
    from .files import Notebook, read_json, state_path
    from .threads import person_marks
    mapped = read_json(state_path(root, "map.json"), {})
    notebook, marks = Notebook(root), person_marks(root)
    orgs = assistant_orgs([{"path": path, "text": notebook.read(path)} for path in notebook.list("orgs")])
    seen, rows = set(), []
    for row in mapped.get("without_page", []):
        address = str(row.get("address") or "").strip()
        if not address or address.casefold() in seen:
            continue
        seen.add(address.casefold())
        rows.append({"name": str(row.get("name") or ""), "email": address,
                     "last": str(row.get("last") or ""),
                     "mails": row.get("mails") if type(row.get("mails")) is int else 0,
                     "sent": row.get("sent") if type(row.get("sent")) is int else 0,
                     "received": row.get("received") if type(row.get("received")) is int else 0})
        # An assistant or service (the owner's 不是人, else its company's page naming it) waits in its own folded group.
        mark = marks.get(address.casefold())
        rows[-1]["machine"] = mark == "not-person" or (mark != "person" and assistant_contact(rows[-1]["name"], address, orgs))
    rows.sort(key=lambda row: (-row["mails"], row["email"].casefold()))
    errors = [row for row in mapped.get("errors", []) if row.get("source") in ("gmail", "outlook")]
    return rows, {"scope": "all available history since 1970" if mapped.get("all_history") else
                   f"last {mapped.get('days', MAP_DAYS)} days", "incomplete": bool(errors),
                   "mailbox_errors": len(errors), "automated": len(mapped.get("automated_correspondents", []))}


def snapshot(root: Path, local: bool = False, *, today: bool = False, public_only: bool = False) -> dict:
    """The page build's data; the whole-notebook tag scans run once in it (tags.held)."""
    from .tags import held
    root = root.resolve()
    local = local and not public_only
    with held(root):
        if local:
            # Tag pages an older writer titled "X [personal]" showed as one repeated "Personal" label; their titles are
            # unmarked once, here on this machine, before the pages are read (#3385).
            from .tag_nodes import repair_titles
            repair_titles(root)
        return _snapshot(root, local=local, today=today, public_only=public_only)


def _night_outcome(status: dict) -> str | None:
    """Only a fixed state may travel to another reader. Never copy the worker's reason."""
    turn = status.get("last_turn") or {}
    failure = status.get("schedule_failure")
    if failure:
        if failure.get("failure_code") == "workspace_routing":
            return "route_failed_again" if turn.get("route_retry") else "route_failed"
        return "failed"
    if turn.get("result") == "running" and turn.get("route_retry"):
        return "retrying"
    if turn.get("result") == "completed" and turn.get("reason") == "No co rem next was recorded in this turn":
        return "unconfirmed"
    return None


def _snapshot(root: Path, local: bool = False, *, today: bool = False, public_only: bool = False) -> dict:
    """Everything the page shows, read once; no model, no writes into the notebook.

    `local`: this machine's own reader (the file snapshot, the loopback live
    reader). Labelled excerpts are added only then; the O Chat view never has them.
    """
    import connectonion
    from .store_messages import owner_addresses, has_message_index
    from .map import needs_review
    from .reviews import WITHDRAWN, listing
    from .tasks import receipt_for
    from .sessions import mentions, reader_fields
    from .reader_model import (session_detail, organisation_fields, organisation_members,
                               organisation_obligations, organisation_logo, PRIVATE)
    notebook = Notebook(root)
    local = local and not public_only
    strip_public = not local
    from . import masked as _masked
    from .tags import COVER_SETS, migrated, page_privacy
    mode = "public" if public_only else "shared"
    cover = set(COVER_SETS[mode])
    legacy = not migrated(root)
    records = []
    raw_texts: dict[str, str] = {}
    private_targets: set[str] = set()
    covered_sources: set[str] = set()
    covered_subjects: set[str] = set()
    paths = [path for category in CATEGORIES if category not in ('sessions', 'logs', 'notes')
             for path in notebook.list(category)] if today else notebook.list()
    if strip_public:
        for path in paths:
            raw = notebook.read(path)
            raw_texts[path] = raw
            if cover.intersection(page_privacy(path, raw, legacy=legacy)):
                private_targets.add(path)
    hidden_names = {name for path in private_targets for name in
                    (Path(path).name, "[[" + path.removesuffix(".md") + "]]", "[[" + path.removesuffix(".md") + "|")}
    projected = {}
    for path, raw in raw_texts.items():
        text = "" if path in private_targets else _shared_text(raw, mode, hidden_names)
        projected[path] = text
        removed = set(raw.splitlines()) - set(text.splitlines()) - {""}
        if removed:
            from .reader_model import CITATION, SOURCE
            covered_subjects.add(path)
            numbers = set(CITATION.findall("\n".join(removed)))
            covered_sources.update(source for number, source in SOURCE.findall(raw) if number in numbers)
    for record in paths:
        # A Bot is its file, not a page (#3726 D9); `_bot_data` lists it. An a17/a18 card awaits its migration.
        if record in private_targets or record.startswith("bots/"):
            continue
        raw_text = raw_texts[record] if strip_public else notebook.read(record)
        text = _without_covered_sources(projected[record], covered_sources) if strip_public else raw_text
        if strip_public and text != projected[record]:
            covered_subjects.add(record)
        levels = page_privacy(record, raw_text, legacy=legacy)
        private_topic = record.startswith("knowledge/") and bool(levels)
        updated = datetime.fromtimestamp(notebook.stamp(record)[0] / 1e9, timezone.utc)
        mask_no = _masked.number(raw_text) if private_topic else None
        records.append({"path": record, "category": record.split("/")[0],
                        "title": _title(record, text) + (" (automated candidate)" if "- Correspondent classification: automated candidate;" in text else ""), "text": text,
                        "updated": updated.isoformat(timespec="seconds"),
                        **({'private': True, 'privacy_tags': sorted(levels)} if levels else {}),
                        **({'masked_number': mask_no} if mask_no else {})})
    # Held for review (#1844): still linkable, left off the contents until promoted.
    held = needs_review(root)
    # A topic nothing names but a common noun ("The draft") joined unrelated people by the
    # phrase alone. It stays openable by path; it is not a thing to list or draw.
    from .topic_map import generic_name
    unnamed = {r["path"] for r in records if r["category"] == "knowledge" and generic_name(PRIVATE.sub("", r["title"]))}
    # What is counted, written, and when it was last active comes from one
    # place (`census`), the same that `co rem status` counts with (#2008).
    from .census import counts, pages, totals, written
    found = pages(root, records=records)
    indexed = has_message_index(state_path(root, "rem.db"))
    mail, index = mail_facts(root), {} if today or strip_public or not indexed else index_rows(root)
    record_paths = {record['path'] for record in records}
    person_names = frozenset(r["title"].casefold() for r in records if r["category"] == "people")
    for record in records:
        record.update(organisation_fields(record, record_paths))
        if record["category"] == "orgs":
            record["private"] = bool(record.get("privacy_tags"))
        if record['category'] == 'orgs':
            record['logo'] = organisation_logo(root, record)
        if record["category"] == "orgs" and BARE_DOMAIN.fullmatch(record["title"]):
            domain = record["title"]
            name = _org_name(domain, record["text"], person_names) or _org_company_name(record["path"], records)
            if name:
                record.update(title=name, domain=domain)
        if record["path"] in mail:
            record["mail"] = mail[record["path"]]
        if record["path"] in index:
            record["index"] = index[record["path"]]
        record["needs_review"] = record["path"] in held
        if record["path"] in unnamed:
            record["unnamed"] = True
        entry = found.get(record["path"])
        if entry:
            record.update(written=entry["written"], last_activity=entry["last"], service=entry["service"], agent=entry.get("agent", False))
        if record["category"] in ("decisions", "knowledge", "principles"):
            record["written"] = written(record["text"])
        if record["category"] in ("people", "orgs", "projects", "decisions", "principles", "knowledge", "skills") and record.get("written"):
            record["written"] = any(
                line.strip() and not line.startswith(("# ", "Investigation:"))
                for line in record["text"].splitlines()
            )
        if record["category"] == "projects" and not today:
            record["private_project"] = bool(record.get("privacy_tags"))
            # 让 Codex 查 (#2909): the run the owner asked for on this page, followed in place.
            if local and record["private_project"] and (receipt := receipt_for(root, record["path"])):
                record["task"] = receipt
            from .project_material import page_state
            record["project_coverage"] = page_state(root, record["path"]).get("last_page_coverage")
        if record["category"] == "sessions":
            session_src = raw_texts.get(record["path"]) or record["text"]
            raw_fields = reader_fields(session_src)
            record.update(reader_fields(record["text"]) if strip_public else raw_fields)
            if strip_public and raw_fields["session_title_hidden"]:
                record.update(session_title_hidden=True, session_title="", session_started_with="")
                record["text"] = re.sub(r"^# .*", "# This session’s content is hidden", record["text"], count=1)

            record.update(session_detail(session_src, private=local))
            # A title taken from a turn that is now labelled says that turn's words; the reader names it in its own
            # language (session_title_hidden), and no copy of the words travels in the record (#3425 follow-up).
            if record["session_title_hidden"]:
                record["title"] = "This session's content is hidden"
    if not today:
        # The Investigate button's label, level costs, run, Undo and waiting rewrite (#3105).
        from .page_runs import states
        found_states = states(root, [r["path"] for r in records if r["category"] in ("people", "orgs", "projects")
                                     or (r["category"] == "knowledge" and "- Tags:" in r["text"])],
                              mail_days=None if indexed else {})
        for record in records:
            if record["path"] in found_states:
                record["investigation"] = found_states[record["path"]]
        # Where each unwritten page stands in the night's queue (#3420): "queued for tonight" was on 1,241
        # pages while a night completed 3 to 10, so the page now says its place and the measured pace.
        from .queue import positions
        places = positions(root)
        for record in records:
            if record["path"] in places:
                record["queue_place"] = places[record["path"]]
    owner = owner_record(root, records)
    if owner in private_targets:
        owner = ""
    organisation_members(records, owner)
    from .org_hierarchy import structure, rollups
    structure(records, owner)
    people = [record for record in records if record["category"] == "people" and record["path"] != owner]
    mentioned = mentions(people, [record for record in records if record["category"] == "sessions"])
    for record in people:
        if record["path"] in mentioned:
            record["session_mentions"] = mentioned[record["path"]]
    groups = {}
    for record in records:
        if record["path"].startswith("skills/catalog/") and record["path"] != "skills/catalog/index.md":
            source = re.search(r"^- File: (.+)$", record["text"], re.MULTILINE)
            if source:
                record["installation"] = source.group(1)
                groups.setdefault(record["title"].casefold(), []).append(record)
    for group in groups.values():
        first = group[0]
        first["installations"] = [{"path": r["path"], "source": r["installation"]} for r in group]
        for other in group[1:]:
            other["catalog_parent"] = first["path"]
    from . import threads
    from .reader_model import cited_context, cited_conversations, relationships, reply_drafts
    links = {} if today else relationships(records)
    for record in records:
        record["relations"] = links.get(record["path"], [])
    if not strip_public and not today:
        # What each person has been told, by the owner or by REM (#3547): only on his own private reader, since it
        # names what was sent to whom; never a shared or public one. A person with none gets no key, so the page
        # draws no empty section. The page texts are already read: the address lookup uses them.
        from .policy import told
        flowed = told(root, texts={r["path"]: r["text"] for r in records if r["category"] == "people"})
        for record in records:
            if record["path"] in flowed:
                record["told"] = flowed[record["path"]]
        # Each counterpart's policy (#3542): what is open to them, what is never mentioned, their level. The
        # owner's own private reader only, as it is his judgement of each person. An agent or a device that
        # has a policy file and no page yet still lists.
        from . import policy_view
        records += policy_view.stubs(root, {record["path"] for record in records})
        held_policies = policy_view.policies(root)
        from ..network.trust import nodes as policy_nodes
        compiled_policies = policy_nodes.index(root)
        for record in records:
            if record["path"] in held_policies:
                record["policy"] = held_policies[record["path"]]
            elif record.get("category") in ("people", "orgs") and record["path"] != owner:
                record["policy"] = policy_view.unwritten()
            elif record.get("category") == "projects":
                record["policy"] = policy_view.project(compiled_policies, record["path"])
    from .reader_model import graph_snapshot, topic_mentions
    from .topic_map import scan_topics, topic_aliases
    # A topic stub has no links of its own yet; the cited sentences that name it are the links.
    topic_rows = {} if today else {path: row for row in scan_topics(notebook, existing_only=True) for path in row['existing']}
    for record in records:
        if record['category'] == 'knowledge':
            candidate = topic_rows.get(record['path'], {'evidence': []})
            record['topic'] = {'aliases': topic_aliases(record['text']),
                               'sessions': candidate.get('sessions', 0), 'skills': candidate.get('skills', 0),
                               'first': candidate.get('first', ''), 'last': candidate.get('last', ''),
                               'doubtful': [d for d in candidate.get('doubtful', []) if d['record'] in record_paths],
                               'mentions': topic_mentions(candidate, record_paths, owner)}
    from .tags import page_tags, vocabulary as tag_vocabulary
    from .tag_nodes import node_record, pages_for_tags
    tag_entries = tag_vocabulary(root, records)
    # A tag is a link to a page (#3140): the person, organisation or project named for it, else its tag page.
    named, present = pages_for_tags(root), {r['path'] for r in records}
    for slug, entry in tag_entries.items():
        if named.get(slug) in private_targets:
            entry.update(label=slug, aliases=[], page="")
            continue
        if entry['kind'] == 'privacy':
            entry['page'] = ''
            continue
        topic = node_record(root, slug) if slug not in named else ''
        entry['page'] = named.get(slug) or (topic if topic in present else '')
    for record in records:
        record['tags'] = list(dict.fromkeys([*page_tags(record['text']), *record.get("privacy_tags", [])]))
    graph = {} if today else graph_snapshot([r for r in records if r['path'] not in unnamed], links,
                                            {r['path']: [m['path'] for m in r['topic']['mentions']]
                                             for r in records if 'topic' in r}, tag_entries)
    # The owner's own reader holds every cited mail of a real notebook (960 citations, ~2.3M characters).
    context_records = [{**r, 'text': _today_text(r['text'])} for r in records
                       if r['category'] in ('people', 'orgs', 'projects')
                       and not (r.get('needs_review') or r.get('service'))] if today else records
    contexts = cited_context(root, context_records, budget=3_000_000, private=local)
    for source in covered_sources:
        contexts.pop(source, None)
    from .project_material import stored
    for record in records:
        if today or record["category"] != "projects":
            continue
        for message in stored(root, record["path"]):
            context = contexts.get(message["source"])
            if context:
                context.setdefault("mapped_session_folder", message["cwd"])
    from .config import read_config
    from . import store
    from .translate import cached_languages, foreign_lines
    from .languages import language_of, owner_language, owner_languages, spoken
    mine = owner_language(root)
    translations = store.translations_map(root) if store.cache_fresh(root, "translations") else None
    for record in records:
        record["translations"] = (translations.get(record["path"], {}) if translations is not None
                                  else cached_languages(root, record["path"]))
        if strip_public and record["translations"]:
            record["translations"] = {lang: _without_covered_sources(_shared_text(body, mode, hidden_names), covered_sources) for lang, body in record["translations"].items()}
        # For the "Read in" menu: what the page is written in, and what this person speaks.
        record["written_in"] = language_of(record["text"])
        # Mostly the owner's language but with prose in another: "mixed", so the reader offers and awaits
        # its translation like an English page's, by the rule co rem translate uses (translate.foreign_lines).
        if mine and record["written_in"] == mine.split("-")[0].lower() and foreign_lines(record["text"], mine):
            record["written_in"] = "mixed"
        if record["category"] == "people":
            record["speaks"] = spoken(record["text"])
    untranslated_cats = ("people", "orgs", "projects", "decisions", "principles", "knowledge", "skills")
    listed_prose = lambda r: (  # noqa: E731
        r.get("written")
        and r["category"] in untranslated_cats
        and not (r.get("needs_review") or r.get("service") or r.get("catalog_parent"))
    )
    written_count = sum(1 for r in records if listed_prose(r))
    untranslated_count = sum(
        1 for r in records
        if listed_prose(r)
        and not any(re.match(r"^zh(?:-|$)", tag, re.I) for tag in r.get("translations", {}))
        and not re.match(r"^zh(?:-|$)", r.get("written_in") or "", re.I)
    )
    candidates, contact_coverage = ([], {}) if today else contact_candidates(root)
    current_status = status(root, include_coverage=False) if today else status(root)
    if not public_only and (outcome := _night_outcome(current_status)):
        current_status["night_outcome"] = outcome
    # Both the day plan and failure evidence can quote private notebook content.
    if not local:
        current_status.pop('day_plan', None)
        failure = current_status.pop('schedule_failure', None)
        if failure and not public_only:
            safe = ('code', 'failure_code', 'failures', 'empty', 'code_error', 'same_error')
            shared = {key: failure[key] for key in safe if key in failure}
            if stuck := failure.get("stuck"):
                flags = ("kind", "skipped", "not_installed", "handled")
                shared["stuck"] = {key: stuck[key] for key in flags if key in stuck}
            if failure.get("since"):
                try:
                    shared["since"] = datetime.fromisoformat(failure["since"]).isoformat()
                except (TypeError, ValueError):
                    shared["since"] = ""
            current_status["schedule_failure"] = shared
    logs = run_logs(root)
    if strip_public:
        # Runner reports and claim diffs may quote a line from before the owner tagged it.
        logs = [{**{key: run[key] for key in ("id", "started_at", "finished_at", "phase", "items", "usage")
                    if key in run}, "outcome": seen_outcome(run),
                 "changed": [path for path in run.get("changed", []) or [] if path in record_paths],
                 "added_lines": {path: n for path, n in (run.get("added_lines") or {}).items() if path in record_paths}}
                for run in logs]
        current_status.update(last_run=logs[0] if logs else None, last_turn=None)
        if current_status.get("round"):
            current_status["round"] = {k: v for k, v in current_status["round"].items() if k in ("state", "since")}
    shown_logs = logs[:20]
    # Busy notebooks can finish twenty turns in a morning. Keep a week of counts without copying their reports.
    as_of = datetime.now(timezone.utc)
    week_start = (as_of - timedelta(days=7)).timestamp()
    visible = {r["path"] for r in records}
    week_additions = []
    for run in logs:
        if not run.get("added_lines"):
            continue
        at = run.get("finished_at") or run["started_at"]
        if datetime.fromisoformat(at).timestamp() >= week_start:
            additions = {path: n for path, n in run["added_lines"].items() if path in visible}
            if additions:
                week_additions.append({"started_at": at, "added_lines": additions})
    translation = next((log for log in logs if log.get("phase") in ("init-translation", "daily-translation")), None)
    if translation and translation not in shown_logs:
        shown_logs.append(translation)
    languages = owner_languages(root)
    absolute = root.resolve()
    home = Path.home().resolve()
    display = ("~" if absolute == home else "~/" + absolute.relative_to(home).as_posix()
               if absolute.is_relative_to(home) else str(absolute))
    config = read_config(root, validated=False)
    data = {"language": config.get("language") or "en",
            # The notebook's clock, as config.yaml saves it (#3517): every time on the page is read in it. None when
            # it has none, and the page then says it shows UTC rather than quietly printing UTC as local time.
            "timezone": (config.get("schedule") or {}).get("timezone") or None,
            "your_languages": languages["languages"],
            # The interface's language, the same rule drafts and the night's translation use.
            "owner_language": owner_language(root),
            "languages_from": "set" if languages["from"].startswith("set") else "detected",
            "root_display": display, "as_of": as_of.isoformat(timespec="seconds"),
            # The release that drew this page: after an upgrade the open page compares it with the Host's.
            "release": _release(),
            # The sidebar footer names the release ("co 1.9.3"), so a report can say which one it was.
            "version": connectonion.__version__,
            "root": str(root), "default_root": root.resolve() == (Path.home() / ".co" / "rem").resolve(),
            "categories": list(CATEGORIES), "records": records, "graph": graph,
            # The vocabulary with counts: chips, tag pages and `tag:` search (docs/cli/rem-tags.md).
            "tags": {slug: entry for slug, entry in tag_entries.items() if entry["count"] or entry["kind"] == "privacy"},
            "contact_candidates": candidates, "contact_coverage": contact_coverage,
            "people_coverage": current_status.get("people_coverage"),
            "drafts": reply_drafts(root, local=local, records=records, omitted=('sessions', 'logs', 'notes') if today else ()),
            "threads": threads.listing(root) if local else {},
            "mail_versions": threads.observed_versions(root, records) if local and indexed else {},
            "source_context": contexts, "source_labels": {k: v for k, v in source_labels(root, records, contexts).items() if k not in covered_sources},
            "conversations": {} if today else cited_conversations(root, contexts, private=local, excluded=covered_sources),
            "shared": not local, "cover_sets": COVER_SETS,
            "status": current_status, "subscriptions": subscriptions(root),
            # What the last night could not read, with its fix (#3353): Today shows it in one line.
            "coverage_gaps": coverage_gaps(root) if local else [],
            "logs": [{**log, "outcome": seen_outcome(log)} for log in shown_logs],
            "first_run_at": logs[-1].get("started_at") if logs else None,
            # The whole last pass for Today's curve (#3391): `logs` keeps only the latest 21 runs, so on a busy
            # night the curve began 90 minutes before dawn and a stuck stretch at 01:12 fell off its left edge.
            "night_runs": night_runs(logs, root=root), "week_additions": week_additions,
            # Which level each stage runs at (config.STAGE_LEVELS): the curve draws a run at its work's depth (#3504).
            "stage_levels": dict(STAGE_LEVELS),
            # Investigations a night really completes (median of the last nights that ran), or None (#3420).
            "night_throughput": _night_throughput(root, logs),
            "reviews": [r for r in listing(root) if r['status'] != WITHDRAWN and (local or all(s in record_paths and s not in covered_subjects for s in r['subjects']))],
            "counts": counts(root, found),
            # People and organisations, one named definition each (census.totals): every surface shows these.
            "totals": totals(found, graph),
            "written_count": written_count,
            "untranslated_count": untranslated_count,
            "owner": owner,
            # The services content is processed by (#3542): listed under Devices, on the owner's reader only.
            "services": _services(root) if local and not today and not public_only else [],
            # What the last night changed in the policies, for 记忆变化 (#3542); None when it changed none.
            "policy_changes": _policy_changes(root) if local and not public_only else None,
            "public_projects": _public_projects(root) if local and not public_only else [],
            # The owner's own addresses, so the reader can tell mail said to him from a list or Bcc copy.
            "owner_addresses": sorted(owner_addresses(root)) if local else [],
            **_bot_data(root, records, public=strip_public)}
    from .project_data import enrich_records
    data['inferred_projects'] = enrich_records(root, records, contexts, local=local, states=data['threads'], owner=owner)
    from .task_questions import pending as task_questions
    data['task_questions'] = task_questions(root) if local and not public_only else []
    cards = bots.active(root)
    data.update(_thread_data(root, records, strip_public, raw_texts))
    # Settings lists them so an ignored sender can be seen again; a shared page names no addresses.
    from .threads import ignored_senders
    data['ignored_senders'] = ignored_senders(root) if local else {}
    from .threads import person_marks
    data['person_marks'] = person_marks(root) if local else {}
    # Settings → Models (#3496 PR 2): the saved mapping, without asking any provider, so a page
    # build stays fast; the provider list arrives when the sheet opens (GET /rem/models). A shared
    # page carries neither the model names nor the runner: they say how this machine spends.
    if local:
        from .connections import connections
        data['connections'] = connections(root, sources=data['subscriptions'], stale=current_status.get('stale_sources', []))
        from .inquiry import routing
        from .models import can_undo, mapping
        data['models'] = {**mapping(read_config(root, validated=False), routing(root)),
                          "can_undo": can_undo(root)}
    # Address-book friends with nothing to read yet: People folds them out of the table (#3347).
    from .onboard import activity, backfill, idle
    if local:
        # Pages made by an older map have no activity or onboarding record; fill them once, locally (#3368).
        backfill(root)
    data['idle_people'] = idle(root)
    # When the owner last talked with each WeChat person: People's columns and its 90-day fold (#3346).
    data['chat_activity'] = activity(root)
    if strip_public:
        data['idle_people'] = [path for path in data['idle_people'] if path in record_paths]
        data['chat_activity'] = {path: {k: v for k, v in row.items() if k != 'preview'}
                                 for path, row in data['chat_activity'].items() if path in record_paths}
    # WeChat and Mail are tags on each person (#3687), in the same chip row and vocabulary as every other tag.
    from .tags import CHANNELS, channel_tags
    for slug, count in channel_tags(records, data['chat_activity'], set(data['idle_people'])).items():
        entry = data['tags'].setdefault(slug, {"label": CHANNELS[slug], "kind": "channel", "aliases": [], "page": "", "count": 0})
        entry["count"] += count
    # The owner's calendars as the night saved them; a shared page carries none of his meetings.
    from .calendar import upcoming
    data['calendar'] = upcoming(root, records, owner) if local else None
    # His open to-dos as the night saved them (#3087); a shared page carries none.
    from .microsoft_todo import read as read_todos
    data['todos'] = read_todos(root) if local else None
    from .todo_marks import listing as todo_marks
    data['todo_marks'] = todo_marks(root) if local else {}
    from .weather import read as read_weather
    data['weather'] = read_weather(root) if local else None  # the forecast is for his place: his own reader only
    from .day_plan import read as read_day_plan
    data['day_plan'] = read_day_plan(root, items=data['today_queue']) if local else None
    from .night import listing as night_outcomes, tally as night_tally
    data['night_outcomes'] = night_outcomes(root, rows=data['today_queue']) if not strip_public else []
    data['night_counts'] = night_tally(root, data['night_outcomes']) if local and not public_only else {}
    from .fetch_stalls import last_night
    # Why nights read nothing: the mailbox, the reason and the pages set aside. Only on the owner's own reader.
    data['night_stall'] = last_night(root) if local else None
    data['active_bots'] = [{key: card[key] for key in ('record', 'name', 'icon') if key in card} for card in cards]
    repositories = {r['path'] for r in records if r.get('repository')}
    outcomes = {row['key']: row for row in data['night_outcomes']}
    for row in data['today_queue']:
        if row['key'] in outcomes:
            row['outcome'] = outcomes[row['key']]
        if cards and not row['closed']:
            row['recommended_bot'] = bots.recommend({**row, 'repo': row['record'] in repositories}, cards)
        # A row the owner handed to an agent from any list carries its run, prepared by the night or not.
        if not strip_public and row.get('outcome', {}).get('kind') != 'task' and (receipt := receipt_for(root, row['key'])):
            row['task'] = receipt
    if cards:
        from .threads import done_key
        picks = {key: row['recommended_bot'] for row in data['today_queue'] if row.get('recommended_bot')
                 for key in row['keys']}
        for record in records:
            for item in record.get('open', []):
                key = done_key(record['path'], item['text'])
                item['recommended_bot'] = picks.get(key) or bots.recommend(
                    {**item, 'repo': record['path'] in repositories, 'tags': record.get('tags', [])}, cards)
    from . import approvals
    data['approval_outcomes'] = approvals.outcomes(root, rows=data['today_queue'], prepared=data['drafts']) if local else []
    data['approval_pending'] = approvals.pending(root) if local else []
    from . import service as clock
    from .morning import sent_by_rem
    moment = clock.now()
    data['sent_by_rem'] = sent_by_rem(root, moment - timedelta(days=1), moment) if local else []
    if not local:
        data['status']['tonight'].pop('unprepared', None)
        for row in data['today_queue']:
            row.pop('reply', None)
            row.pop('sender', None)
    organisation_obligations(records, data['today_queue'])
    from .service import notebook_today, notebook_zone
    rollups(records, notebook_today(root))
    if not today:
        # What happened on each project by week, for its activity strip and the order of the rows (#3096).
        from .project_activity import attach
        data['project_activity'] = attach(records, lambda path: stored(root, path), contexts,
                                          notebook_today(root), notebook_zone(read_config(root)))
    return _today_data(data) if today else data


def _without_covered_sources(text, sources):
    """Drop quoted source definitions and claims citing them in this page's numbering."""
    from .reader_model import CITATION, SOURCE
    numbers = {n for n, source in SOURCE.findall(text) if source in sources} if sources else set()
    if not numbers:
        return text
    return "".join(line for line in text.splitlines(keepends=True) if not numbers.intersection(CITATION.findall(line)))


def _shared_text(text, mode, hidden_names):
    """Project the page and its translated copies with the same link and citation rules."""
    from .store_build import redact_text
    from .reader_model import CITATION
    cleaned = redact_text(text, mode)
    if hidden_names:
        cleaned = "\n".join(line for line in cleaned.splitlines() if not any(name in line for name in hidden_names))
    before = text.partition("\n## Sources")[0]
    prose, heading, sources = cleaned.partition("\n## Sources")
    lost = set(CITATION.findall(before)) - set(CITATION.findall(prose))
    if heading and lost:
        lines = [line for line in sources.splitlines() if not
                 ((m := re.match(r"^- \[(W?\d+)\]", line)) and m[1] in lost)]
        return prose + heading + "\n".join(lines) + "\n"
    return cleaned


def _thread_data(root, records, public, originals):
    from . import census, threads
    from .store_build import _privacy_kind, redact_text
    from .tags import item_tags
    from .today import queue
    inputs = [{'path': path, 'text': text} for path, text in originals.items()] if public else records
    rows = queue(root, records=inputs)
    texts = {r['path']: redact_text(r['text'], 'public') for r in records
             if r['category'] in census.THREAD_KINDS and not r.get('private') and not r.get('private_project')
             and _privacy_kind(r['path'], originals.get(r['path'], r['text']), root) != 'private_page'}
    keys = {threads.done_key(path, text) for path, page in texts.items() for text in census.threads(page)}
    for row in rows:
        row['public'] = row['key'] in keys and (not row.get('counterpart') or row['counterpart'] in texts)
    visible = [row for row in rows if row['public']]
    if public:
        # Copy keys carry the original page text. Only copies that survive redaction may travel.
        titles = {r['path']: r['title'] for r in records}
        fields = ('key', 'keys', 'record', 'text', 'dir', 'since', 'due', 'bucket', 'quiet', 'closed',
                  'rank', 'section', 'public')
        visible = [{field: row[field] for field in fields} for row in visible]
        for row in visible:
            row.update(keys=[key for key in row['keys'] if key in keys], title=titles[row['record']],
                       tags=item_tags(texts, row['record'], row['text']))
    return {'thread_counts': census.thread_counts(rows), 'public_thread_counts': census.thread_counts(visible),
            'public_threads_only': public, 'today_queue': visible if public else rows}


def _today_text(text: str) -> str:
    """Queue inputs only, retaining citation numbers in the original page's namespace."""
    sections = re.split(r'(?=^## )', text, flags=re.M)
    kept = [part for part in sections if re.match(r'## (Facts|Contact|Open threads|Insight)\s*\n', part, re.I)]
    queue = ''.join(part for part in kept if re.match(r'## Open threads\s*\n', part, re.I))
    cited = set(re.findall(r'\[(W?\d{1,3})\]', queue))
    sources = next((part for part in sections if re.match(r'## Sources\s*\n', part, re.I)), '')
    lines = [line for line in sources.splitlines() if
             (match := re.match(r'\s*(?:[-*]\s+\[(W?\d{1,3})\]|(\d{1,3})\.)', line))
             and (match[1] or match[2]) in cited]
    stamp = re.search(r'^Investigation:[^\n]*', text, re.M)
    return '\n\n'.join([text.split('\n', 1)[0], *kept,
                          '## Sources\n' + '\n'.join(lines), stamp[0] if stamp else ''])


def _bot_data(root, records, *, public):
    """Each Bot from its one file (#3726 D9): listed with the records so the reader's Bots place and pages find it,
    with its last words and whether it is working, read from the same file its session lives in."""
    from ..network.trust.tools import get_self_address
    from .store_build import PRIVATE
    from .policy_own import this_device
    rows = bots.listing(root)
    if not rows:
        return {}
    for row in rows:
        bot = bots.read_bot(root, row["slug"])
        messages = [m for m in bot.get("session", {}).get("messages", []) if m.get("role") in ("user", "assistant")
                    and not m.get("internal") and isinstance(m.get("content"), str)]
        last = messages[-1]["content"] if messages else ""
        if public:
            last = "\n".join("1 passage hidden" if PRIVATE.search(line) else line for line in last.splitlines())
        stamp = bots.bot_file(root, row["slug"]).stat().st_mtime
        records.append({"path": row["record"], "category": "bots", "title": f"{row['name']} · {row['title']}".rstrip(" ·"),
                        "text": row["instructions"],
                        "updated": datetime.fromtimestamp(stamp, timezone.utc).isoformat(timespec="seconds"),
                        "bot": {key: row[key] for key in ("role", "status", "icon", "shape", "expression", "color", "skills", "automations", "harness",
                                                          "provider", "model", "device") if key in row}
                               | {"memory": [] if public else row["memory"], "last": bots.preview(last, 240),
                                  "running": (bot.get("host") or {}).get("status") == "running",
                                  "at": stamp if last else None}})
    binding = bots.host_binding(root)
    return {"bot_device": None if public else this_device(), "bot_host": binding.get("address") or get_self_address(root.parent),
            "bot_work": {} if public else bots.bot_work(root)}


def _today_data(data: dict) -> dict:
    """Small, independently usable Today payload; the complete snapshot stays lazy."""
    fields = ('path', 'category', 'title', 'updated', 'written', 'last_activity', 'service', 'agent', 'bot',
              'needs_review', 'catalog_parent', 'mail', 'private_project', 'private', 'privacy_tags', 'masked_number', 'written_in', 'speaks', 'tags')
    records = [{**{key: r[key] for key in fields if key in r}, 'text': bots.preview(r['text'], 4000) if r['category'] == 'bots' else _today_text(r['text']),
                'translations': {tag: _today_text(text) for tag, text in r.get('translations', {}).items()}}
               for r in data['records'] if r['category'] not in ('sessions', 'logs', 'notes')]
    from .reader_model import _source_ids
    ids = _source_ids([r for r in records if r['category'] in ('people', 'orgs', 'projects')
                       and not (r.get('needs_review') or r.get('service'))])
    ids.update(source for draft in data['drafts'] for source in draft.get('sources', []))
    shell = {key: value for key, value in data.items() if key not in
             ('records', 'source_context', 'conversations', 'logs', 'contact_candidates', 'contact_coverage', 'reviews', 'graph')}
    shell.update(records=records, source_context={key: value for key, value in data['source_context'].items() if key in ids})
    # The brief needs pass counts and changed-page ids, never run transcripts.
    shell['brief_logs'] = [{key: run[key] for key in ('id', 'started_at', 'finished_at', 'outcome', 'phase', 'items', 'changed', 'sources')
                           if key in run} for run in data['logs']]
    for brief, run in zip(shell['brief_logs'], data['logs']):
        brief['claim_changes'] = run.get('claim_changes', [])
        brief['failure_reasons'] = _failure_reasons(str(run.get('error', '')))
        if 'translat' in run.get('phase', ''):
            brief['translation_failures'] = sum(page.get('outcome') == 'failed' for page in run.get('pages', []))
    shell['reviews'] = data.get('reviews', [])
    return shell


# A night of 15-minute slots with several runs each stays far below this; a runaway loop cannot bloat the page.
NIGHT_RUNS_MAX = 400
NIGHT_CHANGED_MAX = 40


def _night_throughput(root: Path, logs: list[dict]):
    from .queue import night_pace
    return night_pace(root, logs)


def night_runs(logs: list[dict], *, root: Path | None = None) -> list[dict]:
    """The latest pass (every run in the 18 hours before the newest one, as lastPass() in the reader counts it),
    newest first, as start, end, outcome, phase, items and changed pages: what the sleep curve draws, no transcripts."""
    if not logs:
        return []
    from .night_stats import fill_codex_usage, model_usage

    after = datetime.fromisoformat(logs[0]["started_at"]) - timedelta(hours=18)
    runs = [dict(run) for run in logs[:NIGHT_RUNS_MAX] if datetime.fromisoformat(run["started_at"]) >= after]
    if root is not None:
        fill_codex_usage(root, runs, after)
    rows = []
    for run in runs:
        row = {key: run[key] for key in ("id", "started_at", "finished_at", "phase", "items") if key in run}
        row.update(outcome=seen_outcome(run), changed=list(run.get("changed") or [])[:NIGHT_CHANGED_MAX])
        if not run.get("_usage_in_turn") and (usage := model_usage(run)) is not None:
            row["model_usage"] = usage
        rows.append(row)
    return rows


def _failure_reasons(error: str) -> list[str]:
    """Safe recovery hints for Today, without copying private runner output."""
    patterns = (
        (r'authenticate|authentication|\b40[13]\b|request not allowed',
         'Model access was refused. Restore access before retrying.'),
        (r'timeout|timed out', 'A request timed out.'),
        (r'quota|usage limit|rate limit|\b429\b', 'A model usage limit was reached.'),
    )
    return [hint for pattern, hint in patterns if re.search(pattern, error, re.I)]


_OWNER_HOW_LINE = re.compile(
    r"(?mi)^\s*(?:[-*+]\s+)?\*?\*?How we know them\*?\*?\s*[:：]\s*\*?\*?"
    r"(?:This is the (?:notebook |account )?owner's (?:own )?page|Owner's page)\b"
)
_OWNER_PROSE = re.compile(
    r"(?i)\b(?:The user is the (?:account |notebook )?owner"
    r"|This is the (?:notebook |account )?owner's (?:own )?page)\b"
)


def owner_record(root: Path, records: list[dict] | None = None) -> str:
    """The owner's own page, pinned as "You" at the top of the reader's navigation.

    Reads `.state/map.json` first; when a synced or migrated notebook lacks `owner.record`
    (or points to a merged/missing record), falls back to the person page explicitly marked
    as the owner's page (ignoring trailing `[6]` citations) or carrying an owner address so
    the owner never appears as a counterparty on Today/Waiting.
    """
    from .files import CITATION, EMAIL, EMAIL_LABELS, Notebook, read_json, state_path
    owner = read_json(state_path(root, "map.json"), {}).get("owner") or {}
    record = owner.get("record", "") if isinstance(owner, dict) else ""
    book = Notebook(root)
    if record:
        from .merge import resolve
        resolved = resolve(root, record)
        if (records is not None and any(r.get("path") == resolved for r in records)) or book.exists(resolved):
            return resolved
    if records is not None:
        people = [(r["path"], r.get("text", "")) for r in records
                  if r.get("category") == "people" or str(r.get("path", "")).startswith("people/")]
    else:
        people = [(path, book.read(path)) for path in book.list("people")]
    if not people:
        return record
    for path, text in people:
        cleaned = CITATION.sub("", text).replace("’", "'").replace("‘", "'")
        if _OWNER_HOW_LINE.search(cleaned) or _OWNER_PROSE.search(cleaned.partition("\n## Open threads")[0]):
            return path
    from .store_messages import owner_addresses
    addresses = {addr.casefold() for addr in owner_addresses(root) if addr}
    if addresses:
        for path, text in people:
            own_emails = {
                addr.casefold()
                for line in text.splitlines()[:40]
                if line.strip().lstrip("-*").strip().casefold().startswith(EMAIL_LABELS + ("handles:",))
                for addr in EMAIL.findall(line)
            }
            if own_emails & addresses:
                return path
        for path, text in people:
            if any(addr in text.casefold() for addr in addresses):
                return path
    return record


def _detail_data(full: dict, shell: dict) -> dict:
    """Offline detail stores only what the shell does not already carry."""
    detail = {key: value for key, value in full.items() if key not in shell or value != shell[key]}
    queued = {record['path']: record for record in shell['records']}
    detail['records'] = [{key: value for key, value in record.items()
                          if key in ('path', 'text') or key not in queued.get(record['path'], {})
                          or value != queued[record['path']][key]} for record in full['records']]
    detail['source_context'] = {key: value for key, value in full['source_context'].items()
                                if key not in shell['source_context']}
    return detail


def render(root: Path, *, live: bool = False, local: bool = False, public_only: bool = False) -> str:
    """`live`: served by the Host (rem_http.py), so the page may ask it to translate.
    `local`: read on this machine by its owner (see `snapshot`)."""
    return _page(snapshot(root, local, today=live, public_only=public_only), live=live)


# The remote page, read in O Chat on another device, carries the first screen and every page's metadata;
# a page's body, its translations and its session's turns come from the Host by query when the page opens
# (#3699: 35 MB of reader data no longer fits one frame, and SQLite answers queries -- #3662).
DEFERRED = ("text", "translations", "session_messages")


def _deferred_detail(detail: dict, shell: dict) -> dict:
    """The details without bodies. A shell record keeps its trimmed Today text, so lists and the queue
    still read their facts; a record outside the shell gets an empty one until its page opens."""
    in_shell = {record['path'] for record in shell['records']}
    records = [{**{key: value for key, value in record.items() if key not in DEFERRED},
                **({} if record['path'] in in_shell else {'text': ''}), 'body_deferred': True} if not record['path'].startswith('bots/') else record
               for record in detail['records']]
    return {**detail, 'records': records, 'source_context': {}}


@lru_cache(maxsize=1)
def _reader_fonts():
    """Fontsource Variable 5.3.1 Latin subsets, embedded for file:// and offline Hosts."""
    folder = Path(__file__).with_name("fonts")
    styles = []
    for name, weight in (("Plus Jakarta Sans", "200 800"), ("Bricolage Grotesque", "200 800"), ("JetBrains Mono", "100 800")):
        slug = name.lower().replace(" ", "-")
        data = base64.b64encode((folder / f"{slug}.woff2").read_bytes()).decode("ascii")
        license_text = (folder / f"{slug}-OFL.txt").read_text(encoding="utf-8")
        stretch = "font-stretch:75% 100%;" if name == "Bricolage Grotesque" else ""
        styles.append(f"/* {license_text} */\n@font-face{{font-family:'{name}';font-weight:{weight};{stretch}"
                      f"font-display:swap;src:url(data:font/woff2;base64,{data}) format('woff2')}}")
    return "\n".join(styles)


def _page(full: dict, *, live: bool, compact: bool = False, query_pages: bool = False) -> str:
    shell = full if live else _today_data(full)
    from .live_host import live_link
    # Only the owner's own snapshot of the notebook a live reader serves links to it.
    # A compact page is read on another device, where a localhost link (and its token) has no place.
    link = live_link() if not live and not compact and full.get("default_root") and not full.get("shared") else ""
    data = _script_json({**shell, "live": live, "live_link": link, "deferred_details": True,
                         "detail_url": "/rem/data.json" if live else "",
                         # Only a page the Host serves can fetch the 3D engine; a snapshot draws the 2D map.
                         "graph_3d": GRAPH_3D_URL if live else "", "page_query": query_pages})
    details = None if live else _detail_data(full, shell)
    detail = '' if live else _script_json(_deferred_detail(details, shell) if query_pages else details)
    if compact and len(detail) > 1024 * 1024:
        encoded = base64.b64encode(gzip.compress(detail.encode("utf-8"), compresslevel=4, mtime=0)).decode("ascii")
        if len(encoded) < len(detail):
            detail = json.dumps({"encoding": "gzip+base64", "data": encoded})
    template = TEMPLATE.read_text(encoding="utf-8")
    if PLACEHOLDER not in template:
        raise RuntimeError("reader.html has lost its data placeholder")
    template = template.replace("/*__REM_FONTS__*/", _reader_fonts(), 1)
    page = template.replace(PLACEHOLDER, data, 1).replace('/*__REM_DETAIL__*/', detail, 1)
    if compact:
        from .service import notebook_zone
        zone = notebook_zone({"schedule": {"timezone": full.get("timezone")}})
        page = _build_time(page, full["as_of"], zone, full.get("owner_language"))
    return page.replace('/*__D3__*/', D3.read_text(encoding='utf-8'), 1)


def _script_json(data: dict) -> str:
    data = json.dumps(data, ensure_ascii=False, default=str)
    # Inside a script block only "</script" and the U+2028/9 terminators can break
    # out. Escaping "<" as \u003c keeps the JSON valid and makes note text inert.
    data = data.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return data


def reader_version(root: Path) -> list:
    """Cheap key for the saved pages: a fixed handful of stat calls, never a listing.

    REM's writes touch `.state/reader-changed` (files.atomic_write); the category
    folders' times catch a page added, renamed or removed by hand; the database
    and a nonempty WAL hold committed rows; the notebook's day turns the Today
    queue over. A page edited in place by another tool is caught by the
    background walk (tree_version) each REBUILD_INTERVAL. The template and the package
    version are part of the key, so a new install re-renders even when a release
    changed only Python and left reader.html as it was. The version is the one
    on disk: a Host started before an upgrade put the version in its memory here,
    the build (a new Python) saved pages under the installed one, and the two
    never met, so every page said "Updating…" and every request started a build.
    """
    from .files import CHANGED
    state = root / ".state"
    paths = [root, *(root / name for name in CATEGORIES), state / CHANGED, state / "last-turn.json",
             state / "rem.db", state / "rem.db-wal", root / "notebook.db", TEMPLATE,
             Path(bots.host_binding(root).get("directory", root.parent)) / "session_results.bot-previews"]
    from .service import notebook_today
    # The Today queue and every "overdue" turn over at the notebook's midnight.
    key = [str(root.resolve()), str(TEMPLATE), *_reader_install(),
           str(notebook_today(root)) if root.is_dir() else None]
    for path in paths:
        try:
            info = path.stat()
        except FileNotFoundError:
            info = None
        empty_wal = info is not None and path.name == "rem.db-wal" and not info.st_size
        key.append(None if info is None or empty_wal else [info.st_mtime_ns, info.st_size])
    return key


def reader_path(root: Path) -> Path:
    """Outside the notebook, so nothing under root changes and no collector meets it."""
    digest = hashlib.sha256(str(Path(root).resolve()).encode()).hexdigest()[:12]
    return Path(tempfile.gettempdir()) / f"co-rem-{digest}.html"


def _replace(path: Path, text: str) -> None:
    # The public name is predictable. Write a private random file, then replace
    # the directory entry atomically so a planted link can never be truncated.
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", prefix="co-rem-", suffix=path.suffix,
            dir=path.parent, delete=False,
        ) as output:
            temporary = Path(output.name)
            output.write(text)
        if path.is_symlink():
            raise OSError(f"refusing to replace a planted reader link: {path}")
        if os.name != "nt":
            os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def write_reader(root: Path) -> Path:
    path = reader_path(root)
    _replace(path, render(root, local=True))
    return path


# ---- Saved pages: an open is a file read, the rebuild runs behind it (owner, 2026-11-09) ----
# Rendering a 31,136-file notebook took 35 s for the live page and 73 s for its
# details, and every open did it again. Three builds, each keyed by reader_version:
# "live" is the fast Today shell; "full" is its lazy JSON; "file" is the explicit
# offline snapshot. A build runs once at a time, in a detached process.
BUILDS = {"live.html": "live", "data.json": "full", "file.html": "file", SHARED_PAGE: "shared", REMOTE_PAGE: "remote"}
# A rebuild costs ~100 s of CPU on a real notebook under load, and a night run
# keeps writing: at most one per interval unless the owner acted. Each interval
# the background build walks the notebook (~17 s of stat calls, never on the
# request path) for edits other tools make without REM's writers.
REBUILD_INTERVAL = 600
# "Next pass" and schedule text move with the clock: at most this late.
STALE_SCHEDULE_SECONDS = 3600
STALE_LIVE_SECONDS = 1800
# The live page asks for its details as soon as it loads, so it keeps both current.
NEEDS = {"live.html": ("live", "full"), "data.json": ("full",), "file.html": ("file",), SHARED_PAGE: ("shared",),
         REMOTE_PAGE: ("remote", "full")}
LOG_LINES = 200
# Only with no saved page at all is one rendered while the owner waits, and then
# a line says so at least this often (1.9.3's first open after the upgrade sat
# silent for 1025 s).
PROGRESS_SECONDS = 3.0
# Put on a saved page served while a newer one is built; worded in the reader's
# language, chosen as the page chooses it (uiLanguage in reader.html).
# During an upgrade it names the release being built (data-release), so a page still drawn by the old
# release says so instead of looking like the install did nothing (#3295).
UPDATING = ('<p id="rem-updating" role="status" style="position:fixed;right:16px;bottom:12px;margin:0;'
            'font:12px/18px system-ui,sans-serif;color:#8a8a8a;z-index:9"></p>'
            '<script>(() => { const zh = /^zh(?:-|$)/i.test(window.REM?.owner_language || "")'
            ' || /^zh/i.test(navigator.language || ""); const note = document.getElementById("rem-updating"),'
            ' to = note.dataset?.release || ""; note.textContent = zh ? (to ? "正在更新到 " + to + "…" : "正在更新…")'
            ' : (to ? "Updating to " + to + "…" : "Updating…"); })();</script>')


# The saved pages a person reads; data.json is the live page's details, never altered.
HTML_PAGES = ("live.html", "file.html")


class CacheRefused(OSError):
    """The cache folder exists but is not this user's alone (a shared /tmp)."""


def _cache_dir(*, optional=False) -> Path | None:
    """One private folder per user in the temporary directory, never in the notebook.
    CONNECTONION_REM_CACHE names another folder (each test gets its own)."""
    path = Path(os.environ.get("CONNECTONION_REM_CACHE") or
                Path(tempfile.gettempdir()) / f"co-rem-cache-{os.getuid() if os.name != 'nt' else 'user'}")
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if (path.is_symlink() or not path.is_dir()
            or os.name != "nt" and (info.st_uid != os.getuid() or info.st_mode & 0o077)):
        if optional:
            return None
        raise CacheRefused(f"refusing a reader cache folder another user could change: {path}")
    return path


def _cached(root: Path, name: str, *, optional=False) -> Path | None:
    # The Mac Host and the CLI can use different packages against one notebook.
    # Their generation files, cleanup prefixes and build coordination must agree
    # within each installation. Keep notebook-wide signals and the stable file URL.
    scope = str(Path(root).resolve())
    if name not in ("owner", "bot-host.json", "file.html"):
        scope += "\0" + str(Path(sys.prefix).resolve())
    digest = hashlib.sha256(scope.encode()).hexdigest()[:12]
    directory = _cache_dir(optional=True) if optional else _cache_dir()
    return directory / f"{digest}-{name}" if directory else None


def _read(path: Path):
    if path.is_symlink():
        raise OSError(f"refusing to read a planted reader link: {path}")
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None


def _manifest(root: Path) -> dict:
    """{files: {name: file}, rows: {build: row}}: the one file that says which saved
    pages belong together. It is written last, so a crash midway leaves the
    previous set whole."""
    text = _read(_cached(root, "current.json"))
    manifest = json.loads(text) if text else {"files": {}, "rows": {}}
    release, template = _reader_install()
    rows = {build: row for build, row in manifest["rows"].items()
            if row.get("release") == release and row.get("template") == template}
    return {"rows": rows, "files": {name: file for name, file in manifest["files"].items()
                                    if ("remote" if name == "remote-data.json" else BUILDS.get(name)) in rows}}


def saved(root: Path, build: str) -> dict:
    """{version, tree, as_of, built_at, checked_at} of a build's saved pages; {} before the first."""
    return _manifest(root)["rows"].get(build, {})


def page_path(root: Path, name: str):
    """The saved live.html or data.json of the current set, or the file page; None before.

    The file page keeps one name per notebook: `co rem open` prints that link, and
    a tab already open on it reaches the newest render on reload."""
    file = _manifest(root)["files"].get(name)
    if name == "file.html":
        return _link(root, _cache_dir() / file) if file else None
    return _cache_dir() / file if file else None


def _link(root: Path, current: Path) -> Path | None:
    """The stable file page, brought up to the manifest's set when a build stopped
    between naming that set and copying it here (comparing two files' times)."""
    link = _cached(root, "file.html")
    try:
        info = link.lstat()  # never through a link: a planted one is refused, not followed
    except FileNotFoundError:
        info = None
    if info is not None and stat.S_ISLNK(info.st_mode):
        raise OSError(f"refusing a planted reader link: {link}")
    try:
        current_info = current.lstat()
    except FileNotFoundError:
        return None
    if info is None or info.st_mtime_ns < current_info.st_mtime_ns:
        # A reader can hold an old manifest while a publisher prunes its files.
        text = _read(current)
        if text is None:
            return None
        _replace(link, text)
    return link


def _file_generation_missing(manifest: dict) -> bool:
    file = manifest["files"].get("file.html")
    return not file or not (_cache_dir() / file).is_file()


def _read_page(root: Path, name: str):
    path = page_path(root, name)
    return _read(path) if path else None


def _now() -> float:
    return time.time()


def tree_version(root: Path) -> str:
    """Every file's name, time and size, hashed: the background build's check for
    edits that touch no marker. Left out, as from the marker: the lock's owner
    file, rewritten by the Host's minute tick, and the marker itself. SQLite's
    shared memory changes on reads; an empty WAL has no committed frames."""
    from .files import QUIET_STATE
    files = []
    for directory, dirs, names in os.walk(root):
        dirs[:] = sorted(name for name in dirs if name != ".git")
        for name in sorted(names):
            path = Path(directory) / name
            info = path.lstat()
            if name in QUIET_STATE or name == "rem.db-shm" or name == "rem.db-wal" and not info.st_size:
                continue
            files.append((path.relative_to(root).as_posix(), info.st_mtime_ns, info.st_size))
    return hashlib.sha256(json.dumps(files).encode()).hexdigest()


def _render(root: Path, build: str, as_of: str | None = None) -> tuple[dict, str, float]:
    """({file name: text}, as_of, seconds it took) of one build; nothing is written.
    Builds published together share `as_of`, so the page and its details agree."""
    began = time.monotonic()
    full = snapshot(root, local=True, today=True) if build == "live" else snapshot(root, local=build not in ("remote", "shared"))
    full["as_of"] = as_of or full["as_of"]
    if build == "live":
        texts = {"live.html": _page(full, live=True)}
    elif build == "full":
        texts = {"data.json": json.dumps(full, ensure_ascii=False, default=str)}
    elif build == "shared":
        texts = {SHARED_PAGE: _page(full, live=False, compact=True)}
    elif build == "remote":
        from .calendar import upcoming
        from .microsoft_todo import read as read_todos
        from .tags import privacy_marks
        full["shared"] = False  # The remote owner can open Agenda and To-do.
        full["calendar"] = upcoming(root, full["records"], full["owner"])
        full["todos"] = read_todos(root)
        for section, key in (("calendar", "events"), ("todos", "tasks")):
            if full[section]:
                full[section][key] = [row for row in full[section].get(key, [])
                                      if "sensitive" not in privacy_marks(json.dumps(row, ensure_ascii=False))]
        texts = {REMOTE_PAGE: _page(full, live=False, compact=True, query_pages=True),
                 "remote-data.json": json.dumps(full, ensure_ascii=False, default=str)}
    else:
        texts = {"file.html": _page(full, live=False)}
    return texts, full["as_of"], time.monotonic() - began


def _publish(root: Path, rendered: dict, version: list, tree=None) -> None:
    """New files under a new generation's names, then the manifest naming them. The
    set it replaces is kept for a page still open on it; older ones are removed."""
    release, template = version[2:4]
    manifest, generation = _manifest(root), f"{time.time_ns():x}"
    files, rows = dict(manifest["files"]), dict(manifest["rows"])
    prefix = _cached(root, "").name
    for build, (texts, as_of, took) in rendered.items():
        for name, text in texts.items():
            files[name] = f"{prefix}{generation}-{name}"
            _replace(_cache_dir() / files[name], text)
        rows[build] = {"version": version, "tree": tree, "as_of": as_of, "took": took,
                       "release": release, "template": template, "built_at": _now(), "checked_at": _now()}
        if build == "file":
            rows[build]["digest"] = hashlib.sha256(texts["file.html"].encode()).hexdigest()
    import connectonion
    if connectonion.__version__ != release or [release, template] != _reader_install():
        raise RuntimeError("Reader release or template changed during build")
    _replace(_cached(root, "current.json"), json.dumps({"files": files, "rows": rows}))
    # Then the stable link, copied from the set the manifest now names; page_path
    # repairs it if a build stops between the two.
    if "file.html" in files:
        _link(root, _cache_dir() / files["file.html"])
    keep = {*files.values(), *manifest["files"].values(), _cached(root, "file.html").name}
    for old in os.listdir(_cache_dir()):
        if old.startswith(prefix) and old.endswith((*BUILDS, "remote-data.json")) and old not in keep:
            (_cache_dir() / old).unlink(missing_ok=True)


def coverage_gaps(root):
    from .coverage import stored
    return stored(root)


def _release() -> str:
    from .live_host import version_on_disk
    from importlib.metadata import distributions
    import connectonion
    dist = next(distributions(name="connectonion"), None)
    # A source checkout on PYTHONPATH may shadow an unrelated installed distribution.
    if dist and Path(dist.locate_file("connectonion/__init__.py")).resolve() == Path(connectonion.__file__).resolve():
        return dist.version
    return version_on_disk()


def _outgoing() -> bool:
    """This process runs a release other than the installed one: an upgrade replaced its files."""
    import connectonion
    return connectonion.__version__ != _release()


def _reader_install():
    from .reader_template import part_stamp, ui_parts
    fingerprint = hashlib.sha256(json.dumps(part_stamp(ui_parts())).encode()).hexdigest()
    return [_release(), fingerprint]


def _checked(root: Path, build: str, moment: float) -> None:
    manifest = _manifest(root)
    manifest["rows"][build] = {**manifest["rows"][build], "checked_at": moment}
    _replace(_cached(root, "current.json"), json.dumps(manifest))


def refresh_remote(root: Path):
    """Publish the phone's shell without restarting an in-flight full snapshot."""
    return owner_changed(root, ("remote",))


def owner_changed(root: Path, builds=("live", "full")) -> bool:
    """The owner acted (in the reader, or an explicit co rem open): rebuild now, not
    at the next interval. A build already running sees this and passes again.
    True when a build is running or was started."""
    try:
        # Shell-only actions queue that build without making an in-flight full
        # snapshot repeat. Page edits still invalidate the worker's current pass.
        if "full" in builds:
            _replace(_cached(root, "owner"), str(_now()))
        return _spawn_refresh(root, builds)
    except CacheRefused:
        return False


def _owner_since(root: Path, moment: float) -> bool:
    try:
        return float(_read(_cached(root, "owner")) or 0) >= moment
    except ValueError:
        # Unreadable: assume the owner just acted, once, rather than miss it.
        _replace(_cached(root, "owner"), str(_now()))
        return True


def failure(root: Path):
    """{at, log} of the newest background build when it failed; None otherwise."""
    text = _read(_cached(root, "failed.json"))
    return json.loads(text) if text else None


def _install_stamp():
    """[release, template stat] of what is installed now, or None while an upgrade is still writing it."""
    try:
        return _reader_install()
    except (OSError, SyntaxError, ImportError):  # mid-upgrade: a file missing or half-written
        return None


def _keep_failure(root: Path) -> None:
    # The install it failed under: a failure is a reason to wait only while that install is what runs (#3112).
    _replace(_cached(root, "failed.json"),
             json.dumps({"at": datetime.fromtimestamp(_now(), timezone.utc).isoformat(timespec="seconds"),
                         "seconds": _now(), "log": str(_cached(root, "build.log")), "install": _install_stamp()}))


@contextmanager
def _building(root: Path):
    """Yields whether this caller holds the one build lock; it never waits for it."""
    from .files import _try_lock
    fd = os.open(_cached(root, "build.lock"), os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        try:
            _try_lock(fd)
            held = True
        except BlockingIOError:
            held = False
        yield held
    finally:
        os.close(fd)


def refresh(root: Path, builds=("live", "full")) -> bool:
    """The background build: bring only the requested saved pages,
    up to date, unless a build runs (False then). It passes again only for an owner
    action made meanwhile, also one made after its last look (bounded); other writes
    wait for the next interval."""
    for _ in range(3):
        finished = _refresh_once(root, builds)
        if finished is None:
            return False
        pending = _pending_builds(root)
        if not pending and not _owner_since(root, finished):
            return True
        if pending:
            builds = pending
    if pending := _pending_builds(root):
        _spawn_refresh(root, pending)
    return True


def _pending_builds(root: Path) -> list[str]:
    """Only explicitly requested builds wait behind the current worker."""
    return [build for build in BUILDS.values() if _cached(root, f"pending-{build}").is_file()]


def _refresh_once(root: Path, builds):
    """The start of the last pass, after the lock is released; None when another build ran."""
    with _building(root) as mine:
        if not mine:
            return None
        from .store import prepare_reader_index
        index_rebuilt = prepare_reader_index(root)
        pending = _pending_builds(root)
        wanted = [build for build in BUILDS.values() if build in builds or build in pending]
        for build in pending:
            _cached(root, f"pending-{build}").unlink()
        for _ in range(3):
            started, version = _now(), reader_version(root)
            manifest = _manifest(root)
            rows = {build: manifest["rows"].get(build, {}) for build in wanted}
            stale = [build for build in wanted if index_rebuilt or _behind(rows[build], version, started, build)]
            # A failed JSON read invalidates just that generation. A newer publish
            # between the failure and this worker already satisfies the request.
            for build, name in (("full", "data.json"), ("remote", "remote-data.json")):
                if build in wanted and build not in stale:
                    invalid = _read(_cached(root, "invalid-" + build))
                    if invalid and invalid == manifest["files"].get(name):
                        stale.append(build)
            if "file" in wanted and "file" not in stale and _file_generation_missing(manifest):
                stale.append("file")
            index_rebuilt = False
            tree = None
            if any(_unchecked(rows[build], started) for build in wanted if build not in stale):
                tree = tree_version(root)
                for build in wanted:
                    if build in stale:
                        continue
                    if rows[build].get("tree") != tree:
                        stale.append(build)
                    else:
                        _checked(root, build, started)
            if not stale:
                return started
            # Walked before rendering, so the page carries the tree it was built from
            # and the next check does not rebuild it again (+17 s on a 100 s build).
            tree = tree or tree_version(root)
            as_of = datetime.fromtimestamp(_now(), timezone.utc).isoformat(timespec="seconds")
            full_stamp = as_of
            if "full" in stale and "live" not in stale:
                live = saved(root, "live")
                if not _behind(live, version, started, "live"):
                    full_stamp = live["as_of"]
            rendered = {build: _render(root, build, full_stamp if build == "full" else as_of) for build in stale}
            _publish(root, rendered, version, tree)
            _cached(root, "failed.json").unlink(missing_ok=True)
            if not _owner_since(root, started):
                return started
        return started


def _behind(row: dict, version: list, moment: float, build=None) -> bool:
    """Rebuild without walking: the key changed, or the clock text is an hour old."""
    if build == "live" and row.get("as_of") and moment - datetime.fromisoformat(row["as_of"]).timestamp() >= STALE_LIVE_SECONDS:
        return True
    return row.get("version") != version or moment - row.get("built_at", 0) >= STALE_SCHEDULE_SECONDS


def _unchecked(row: dict, moment: float) -> bool:
    return moment - row.get("checked_at", 0) >= REBUILD_INTERVAL


def main(argv) -> None:
    """The detached build (python -m connectonion.rem.reader ROOT BUILD...)."""
    root = Path(argv[0])
    begun = _install_stamp()
    try:
        ran = refresh(root, argv[1:])
    except Exception:
        # A build an upgrade broke under it (`uv tool install --force` removes the package mid-render) is not a
        # failure of the new install. Recorded with the new install's stamp, it backed every retry off for
        # REBUILD_INTERVAL and the old page stayed up 10-18 minutes after rc7 and rc8 (#3295). Only a build that
        # failed on the install it began with backs off; otherwise the next read rebuilds at once.
        if begun is not None and _install_stamp() == begun:
            _keep_failure(root)
        raise  # the traceback is the log's last lines
    if not ran:
        # Run by hand while the Host's build held the lock, this printed nothing and changed nothing (#3112).
        print("Another build is running; it saves the pages when it finishes.")
        return
    # After the pages are saved, and outside the build's failure: a Host that
    # could not be replaced is not a failed build, and the log says why in a line.
    # Any error, because the expected one is an upgrade still being written under
    # this build (a half-written _version.py raises SyntaxError, a module mid-copy
    # ImportError); a stop that failed is OSError. The next build tries again.
    from .live_host import renew_idle
    try:
        renew_idle()
    except Exception as error:
        print(f"The pages are saved; the server from before the upgrade was not replaced: {error}")


def _spawn_refresh(root: Path, builds) -> bool:
    """Start the detached build; True when one is running or was started. A build
    that failed is not started again within REBUILD_INTERVAL."""
    for build in builds:
        _replace(_cached(root, f"pending-{build}"), "requested")
    with _building(root) as free:
        if not free:
            return True
    failed = failure(root)
    # Backed off only while the install it failed under is still the one installed: an upgrade that finished
    # since (or one that was mid-write then, recorded as None) is a new cause, tried now (#3112).
    install = _install_stamp()
    same_install = install is not None and failed is not None and failed.get("install") == install
    if same_install and _now() - failed.get("seconds", 0) < REBUILD_INTERVAL:
        return False
    log = _cached(root, "build.log")
    kept = (_read(log) or "").splitlines(keepends=True)[-LOG_LINES:]
    _replace(log, "".join(kept))
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(log, flags, 0o600), "ab") as output:
        subprocess.Popen([sys.executable, "-m", "connectonion.rem.reader", str(root), *builds],
                         stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                         start_new_session=True)
    return True


def cached_page(root: Path, name: str, *, owner: bool = False, say=None) -> tuple[str | None, bool]:
    """(the saved page, whether a newer one is being built). Never waits on a build:
    a compatible saved page is returned at once, marked
    "Updating…" while its rebuild runs behind it (at once when the owner asked,
    `owner`, or after the rebuild interval). Only with no compatible page is the first built
    here, saying so through `say`. A cache folder that is refused is not used: the
    owner page is rendered now, as before saved pages. A remote request never
    builds in line, because its client has a short request deadline."""
    try:
        version = reader_version(root)
        text, row = _saved_generation(root, name)
        fallback = text is None and name in ('live.html', 'file.html')
        if fallback:
            text, row = _saved_generation(root, 'file.html')
            fallback = text is not None
    except CacheRefused:
        if name in (SHARED_PAGE, REMOTE_PAGE):
            return None, False
        with _saying(say, "Rendering the notebook (its saved pages cannot be used)"):
            return _render(root, BUILDS[name])[0][name], False
    if name in (SHARED_PAGE, REMOTE_PAGE):
        return (text if row.get("version") == version else None), _rebuild_stale(root, name, version, owner=True)
    if text is None:
        text, row = _first_page(root, name, version, say)
    building = _rebuild_stale(root, name, version, owner=owner)
    # The banner is HTML, for the pages only: the details are JSON the page parses,
    # and anything after them broke every deferred page (1.9.6rc2). The open page
    # learns of a newer render from /rem/version.
    if name == "live.html":
        from .config import read_config
        from .languages import owner_language
        from .service import notebook_zone
        stamp = row.get("as_of")
        if stamp:
            zone = notebook_zone(read_config(root))
            drawn = datetime.fromisoformat(stamp).astimezone(zone)
            current = datetime.fromtimestamp(_now(), zone)
            if drawn.date() != current.date() or current.timestamp() - drawn.timestamp() >= STALE_LIVE_SECONDS:
                if not building:
                    building = owner_changed(root)
                text = _build_time(text, stamp, zone, owner_language(root), updating=True)
                if not fallback:
                    return text, building
        if fallback:
            text += ('<script>const pollLive=setInterval(async()=>{const r=await fetch("/rem/version");'
                     'if(r.ok && (await r.json()).as_of){clearInterval(pollLive);location.reload()}},4000)</script>')
    if building and name in HTML_PAGES and row.get("version") != version:
        text = _updating(text)
    return text, building


_PAGE_SOURCE: dict = {}


def page_record(root: Path, path: str) -> dict:
    """One page as the reader draws it, with the sources it cites: the answer to the remote reader's
    `WIKI_READ {op: "page"}` (#3699). The body and shell share one server-redacted generation."""
    from .reader_model import _source_ids
    version = reader_version(root)
    manifest = _manifest(root)
    current = manifest["rows"].get("remote", {}).get("version") == version
    file = manifest["files"].get("remote-data.json")
    text = _read(_cache_dir() / file) if current and file else None
    if text is None:
        _rebuild_stale(root, REMOTE_PAGE, version, owner=True)
    if text is None:
        raise RemError("REM is preparing your notebook. Try again shortly.")
    key = str(_cache_dir() / file)
    source = _PAGE_SOURCE.get(key)
    if source is None:
        full = json.loads(text)
        source = ({row["path"]: row for row in full["records"]}, full.get("source_context", {}))
        _PAGE_SOURCE.clear()
        _PAGE_SOURCE[key] = source
    records, contexts = source
    if path not in records:
        raise RemError(f"No page {path} in this notebook")
    record = records[path]
    cited = _source_ids([record])
    return {"record": record, "source_context": {k: contexts[k] for k in cited if k in contexts}}


def _saved_generation(root, name):
    """Read the file and its timestamp from one manifest generation."""
    manifest = _manifest(root)
    file = manifest['files'].get(name)
    if not file:
        return None, {}
    path = _cache_dir() / file
    if name == 'file.html':
        _link(root, path)
    row = manifest["rows"][BUILDS[name]]
    text = _read(path)
    if text is None and name == "file.html":
        stable = _read(_cached(root, name))
        if stable and hashlib.sha256(stable.encode()).hexdigest() == row.get("digest"):
            text = stable
    return text, row


def _saved_page(root: Path, name: str):
    return _read_page(root, name) or (_read_page(root, "file.html") if name == "live.html" else None)


def _build_time(page, stamp, zone, language, updating=False):
    drawn = datetime.fromisoformat(stamp).astimezone(zone)
    zh = (language or "").startswith("zh")
    label = ("正在更新 · 上次更新" if zh else "Updating · Last updated") if updating else ("快照" if zh else "Snapshot")
    display = drawn.strftime("%Y-%m-%d %H:%M" if updating else "%H:%M")
    style = "position:sticky;top:0;z-index:10;padding:8px 16px;background:var(--paper);color:var(--ink)"
    separator = " " if updating else " · "
    line = (f'<div id="rem-build-time" role="status" style="{style}">{label}{separator}'
            f'<time datetime="{html.escape(stamp)}">{display}</time></div>')
    if updating:
        line += '<style>#rem-build-time ~ .app{opacity:.55}</style>'
    return page.replace("<body>", "<body>" + line, 1)


def _updating(page: str, release: str = "") -> str:
    mark = UPDATING.replace('<p id="rem-updating"', f'<p id="rem-updating" data-release="{html.escape(release)}"', 1) \
        if release else UPDATING
    head, body, tail = page.rpartition("</body>")
    return head + mark + body + tail if body else page + mark


def _first_page(root: Path, name: str, version: list, say) -> tuple[str, dict]:
    """No saved page at all: render it here, once. A build already running is not
    run twice; its page is taken the moment it is published."""
    build = BUILDS[name]
    with _saying(say, "Rendering this notebook for the first time; later opens show the saved page at once"):
        while True:
            with _building(root) as mine:
                if mine:
                    text, row = _saved_generation(root, name)
                    if text is None:
                        from .store import prepare_reader_index
                        if prepare_reader_index(root):
                            version = reader_version(root)
                        together = [build]
                        as_of = datetime.fromtimestamp(_now(), timezone.utc).isoformat(timespec="seconds")  # one time for the set
                        rendered = {b: _render(root, b, as_of) for b in together}
                        if _outgoing():
                            # A Host left behind by an upgrade serves this one request and saves nothing
                            # (#3721): its build would mix two releases; the replacement publishes.
                            return rendered[build][0][name], {"as_of": rendered[build][1], "release": version[2]}
                        _publish(root, rendered, version)
                        text, row = _saved_generation(root, name)
                    return text, row
            text, row = _saved_generation(root, name)
            if text is not None:
                return text, row
            time.sleep(0.2)


@contextmanager
def _saying(say, text: str):
    """`text` now, then the seconds so far every PROGRESS_SECONDS until the block ends."""
    if say is None:
        yield
        return
    import threading
    done, began = threading.Event(), time.monotonic()

    def tick():
        while not done.wait(PROGRESS_SECONDS):
            say(f"Still rendering, {time.monotonic() - began:.0f} s…")
    say(text + "…")
    ticker = threading.Thread(target=tick, daemon=True)
    ticker.start()
    try:
        yield
    finally:
        done.set()
        ticker.join()


def latest(root: Path) -> dict:
    """When the live page was rendered and whether the newest build failed (polled by
    the open page); starts a rebuild when one is due."""
    try:
        building = _rebuild_stale(root, "live.html", reader_version(root))
        row = saved(root, "live")
        # `building` lets the open page take down its "Updating…" line once no newer page is coming (Mac review of rc30).
        # `installed`: the release on disk; `release`: the one that drew the saved page. When they differ the
        # new page is still being built, and the open page waits for it instead of reloading the old one.
        return {"as_of": row.get("as_of"), "failed": failure(root), "building": bool(building),
                "release": row.get("release"), "installed": _release()}
    except CacheRefused:
        return {"as_of": None, "failed": None, "building": False, "release": None, "installed": _release()}


def _rebuild_stale(root: Path, name: str, version: list, *, owner: bool = False) -> bool:
    """Start the background build when this page needs one that is missing, behind the
    key, or older than REBUILD_INTERVAL, and it is due (owner: now). True when a
    build was started or is running."""
    manifest = _manifest(root)
    rows = {build: manifest["rows"].get(build, {}) for build in NEEDS[name]}
    missing = [build for build in NEEDS[name] if not rows[build]]
    if name == "file.html" and not missing and _file_generation_missing(manifest):
        missing.append("file")
    behind = [build for build in NEEDS[name] if rows[build] and _behind(rows[build], version, _now(), build)]
    unchecked = [build for build in NEEDS[name] if rows[build] and _unchecked(rows[build], _now())]
    last = max((rows[build].get("built_at", 0) for build in NEEDS[name] if rows[build]), default=0)
    pending = _pending_builds(root)
    if behind and owner:
        if name in ("file.html", SHARED_PAGE, REMOTE_PAGE):
            return _spawn_refresh(root, NEEDS[name])
        return owner_changed(root)
    if missing or behind and _now() - last >= REBUILD_INTERVAL:
        return _spawn_refresh(root, list(dict.fromkeys(pending + missing + behind + unchecked)))
    if pending or unchecked:  # the walk decides, in the background, whether anything changed
        _spawn_refresh(root, list(dict.fromkeys(pending + unchecked)))
    return False


def open_reader(root: Path, *, launch: bool = True) -> Path:
    path = write_reader(root)
    if launch:
        webbrowser.open(path.as_uri())
    return path


# The live view: O Chat reads the default notebook from the owner's `co ai` Host
# over OIP (`WIKI_READ`, #1637). The route and whether it exists live here only.
LIVE_REM_URL = "https://chat.openonion.ai/{address}/rem"

# The /rem route is paired with O Chat; old /wiki links redirect there.
LIVE_REM_SERVED = True

# A bare `co rem open` opens the live reader on this computer, served by the
# co ai Host and able to translate (owner, 2026-10-15; before, #1828 made the
# snapshot the default). The snapshot is the fallback, or asked for with --local;
# the O Chat view, for another device, with --live.
LIVE_HINT = "co rem open --live   (the live view in O Chat; starts co ai automatically)"


# Let routine three-second probes keep their single request. Pairing allows
# eight seconds, enough for a second read without cutting the first one short.
_PRESENCE_DELAY = 3.0
PAIR_CHECK_SECONDS = 8.0


def host_online(address: str, timeout: float = 3.0) -> bool:
    """Is the Host for this address answering right now? No model, no login.

    Online is what a client can connect to: the relay holds the Host's announce
    socket (how O Chat reaches a Host behind NAT or on another machine), or,
    failing that, an announced endpoint answers /info as that address -- the
    same two routes connect() takes. The whole check is bounded by `timeout`;
    no answer in time reads as offline and costs a snapshot, never a dead page.
    """
    import asyncio
    import importlib
    from ..backend import backend_ws_url
    # By import_module: connectonion.network re-exports a connect() that shadows the module.
    connect = importlib.import_module("connectonion.network.connect")
    relay = backend_ws_url()

    async def presence() -> bool:
        try:
            return await connect.relay_presence(address, relay, timeout)
        except (OSError, ValueError, TypeError, AttributeError):
            # A lost connection or malformed record is not proof of reachability.
            return False

    async def direct() -> bool:
        try:
            return await connect.resolve_endpoint(address, relay, timeout) is not None
        except OSError:
            # A network change must not discard a pending relay response.
            return False

    async def check() -> bool:
        if timeout < 2 * _PRESENCE_DELAY:
            return await presence() or await direct()

        pending = {asyncio.create_task(presence())}
        try:
            # Only a stalled read needs a second connection. Keep the original
            # alive and give direct discovery a turn even if both reads stall.
            while True:
                done, pending = await asyncio.wait(
                    pending, timeout=_PRESENCE_DELAY, return_when=asyncio.FIRST_COMPLETED
                )
                if any(task.result() for task in done):
                    return True
                if done or len(pending) == 2:
                    break
                pending.add(asyncio.create_task(presence()))
            pending.add(asyncio.create_task(direct()))
            for result in asyncio.as_completed(pending):
                if await result:
                    return True
            return False
        finally:
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

    async def bounded() -> bool:
        try:
            return await asyncio.wait_for(check(), timeout)
        except asyncio.TimeoutError:
            return False
    return asyncio.run(bounded())


def open_snapshot(root: Path, *, launch: bool, say=None, **notes) -> dict:
    """The saved offline page, at once; an explicit open is the owner acting, so a
    stale one starts its rebuild now."""
    try:
        text, building = cached_page(root, "file.html", owner=True, say=say)
        path, failed = _file_page(root, text), failure(root)
    except CacheRefused as refused:
        with _saying(say, "Rendering the notebook (its saved pages cannot be used)"):
            path = write_reader(root)
        return {"page": str(path), "link": path.as_uri(), "launched": _launch(path, launch),
                "note": f"rendered now, not from a saved page: {refused}", **notes}
    note = "the notebook as of its last render"
    if building:
        note += "; a newer page is being built, co rem open again in a minute shows it"
    if failed:
        note += f"; the newest rebuild failed at {failed['at']} (details: {failed['log']})"
    return {"page": str(path), "link": path.as_uri(), "launched": _launch(path, launch), "note": note, **notes}


def _file_page(root: Path, text: str) -> Path:
    """The stable file page, showing `text`. One that differs from the current set
    (marked "Updating…", or an older release's) is dated before every set, so the
    next publish, or the next open, replaces it."""
    current = page_path(root, "file.html")
    if current is not None and _read(current) == text:
        return current
    link = _cached(root, "file.html")
    _replace(link, text)
    os.utime(link, ns=(0, 0))
    return link


def _launch(path: Path, launch: bool) -> bool:
    if launch:
        webbrowser.open(path.as_uri())
    return launch


def _has_saved_page(root: Path, name: str = "file.html") -> bool:
    try:
        return _saved_page(root, name) is not None
    except CacheRefused:
        return False


def gui_available() -> bool:
    """Is there a local graphical desktop session able to open a browser? Never True on headless servers."""
    if sys.platform == "darwin":
        from .live_host import launch_session
        return launch_session() == "Aqua"
    if sys.platform.startswith("linux"):
        return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    return os.name == "nt"


def _focus_existing_tab(url: str) -> bool:
    """Best-effort macOS tab focus for an already-open local REM reader tab to avoid duplicate tabs."""
    if sys.platform != "darwin":
        return False
    base = url.split("?")[0].rstrip("/")
    if not base.startswith("http://127.0.0.1:"):
        return False
    safe_base = base.replace("\\", "\\\\").replace('"', '\\"')
    script = (
        f'set targetPrefix to "{safe_base}"\n'
        'repeat with appName in {"Google Chrome", "Arc", "Brave Browser"}\n'
        '  if application appName is running then\n'
        '    try\n'
        '      tell application appName\n'
        '        repeat with w in windows\n'
        '          set tabIndex to 0\n'
        '          repeat with t in tabs of w\n'
        '            set tabIndex to tabIndex + 1\n'
        '            if (URL of t as text) starts with targetPrefix then\n'
        '              set active tab index of w to tabIndex\n'
        '              set index of w to 1\n'
        '              activate\n'
        '              return "focused"\n'
        '            end if\n'
        '          end repeat\n'
        '        end repeat\n'
        '      end tell\n'
        '    end try\n'
        '  end if\n'
        'end repeat\n'
        'if application "Safari" is running then\n'
        '  try\n'
        '    tell application "Safari"\n'
        '      repeat with w in windows\n'
        '        repeat with t in tabs of w\n'
        '          if (URL of t as text) starts with targetPrefix then\n'
        '            set current tab of w to t\n'
        '            set index of w to 1\n'
        '            activate\n'
        '            return "focused"\n'
        '          end if\n'
        '        end repeat\n'
        '      end repeat\n'
        '    end tell\n'
        '  end try\n'
        'end if\n'
        'return ""\n'
    )
    try:
        done = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=2)
        return done.returncode == 0 and done.stdout.strip() == "focused"
    except (OSError, subprocess.TimeoutExpired):
        return False


def _active_reader_open(address: str | None, *, max_age_s: float = 90.0) -> bool:
    """Is an authenticated REM live reader tab currently polling the local Host?"""
    if not address:
        return False
    from .live_host import local_reader, reader_token
    from ..project import selected_identity_dir
    base = local_reader(address)
    if not base:
        return False
    try:
        import httpx
        token = reader_token(selected_identity_dir())
        response = httpx.get(f"{base}/rem/version?probe=1", headers={"Cookie": f"co_rem={token}"}, timeout=1.0)
        if response.status_code != 200:
            return False
        age = response.json().get("active_reader_age_s")
        return isinstance(age, (int, float)) and age < max_age_s
    except Exception:
        return False


def open_morning(root: Path, address: str | None, *, launch: bool = True, now=None) -> dict:
    """Safe daily morning REM reader open (#3474): GUI-only, initialized-only, daily deduped, no duplicate tabs."""
    from datetime import datetime, timezone
    from .config import read_config
    from .files import read_json, state_path, write_json
    from .service import notebook_zone

    root = Path(root)
    if not (root / "config.yaml").is_file():
        return {"outcome": "skipped", "reason": "REM notebook is not initialized yet"}
    if not gui_available():
        return {"outcome": "skipped", "reason": "no local graphical session is available"}

    moment = now() if now is not None else datetime.now(timezone.utc)
    zone = notebook_zone(read_config(root))
    local_day = moment.astimezone(zone).date().isoformat()
    marker = state_path(root, "morning-open.json")
    saved = read_json(marker, {})
    if saved.get("date") == local_day:
        return {"outcome": "skipped", "reason": f"REM reader was already opened today ({local_day})", "date": local_day}
    if _active_reader_open(address):
        write_json(marker, {"date": local_day, "at": moment.isoformat(), "status": "already_open"})
        return {"outcome": "skipped", "reason": "REM reader is already open in a browser tab", "date": local_day}

    result = local_or_snapshot(root, address, launch=launch)
    write_json(marker, {"date": local_day, "at": moment.isoformat(), "status": "opened", "page": result.get("page")})
    return {**result, "outcome": "opened", "date": local_day}


def local_or_snapshot(root: Path, address, *, launch: bool, say=None) -> dict:
    """What a bare `co rem open` shows: the reader served by this computer's co ai
    Host (started when none runs), or the snapshot, saying why."""
    if not address:
        return open_snapshot(root, launch=launch, say=say, live=(
            "only the default notebook (~/.co/rem) with a co ai identity has a live reader"))
    from .live_host import STARTING, Notice, ensure_local
    try:
        url, failure = ensure_local(address)
    except (OSError, RemError) as error:
        url, failure = None, f"could not start co ai: {error}; run `co ai` to diagnose"
    if failure == STARTING or isinstance(failure, Notice):
        return open_snapshot(root, launch=launch, say=say, live=failure)
    if failure:
        # The page the owner asked for still opens: a fallback, not a failure.
        return open_snapshot(root, launch=launch, say=say, live=f"Live reader unavailable: {failure}; showing a snapshot")
    if _has_saved_page(root):  # an explicit open is the owner acting
        _rebuild_stale(root, "live.html", reader_version(root), owner=True)
    reused_tab = False
    if launch:
        reused_tab = _focus_existing_tab(url)
        if not reused_tab:
            webbrowser.open(url)
    return {"page": url.split("?")[0], "link": url, "launched": launch,
            **({"reused_tab": True} if reused_tab else {}),
            "note": "the live reader, served by co ai on this computer; it can translate a page"}


def live_or_snapshot(root: Path, address, *, live: bool, launch: bool, say=None, pair: bool = False) -> dict:
    """What `co rem open` shows: the live view only when it is wanted, belongs to
    this notebook, and its Host answers; otherwise the snapshot, saying why."""
    if not live:
        return open_snapshot(root, launch=launch, say=say, **({"live_view": LIVE_HINT} if address else {}))
    if not address:
        return open_snapshot(root, launch=launch, say=say, live=(
            "only the default notebook (~/.co/rem) with a co ai identity has a live view"))
    from .live_host import Notice, ensure_online, outdated, recorded_gone
    url = LIVE_REM_URL.format(address=address)
    # The code needs no network, so it is on screen before anyone waits for one (#4022).
    paired = pair_link(root, url) if pair else None
    if paired and say:
        say("Connecting this computer, so that the phone can reach it…")
    try:
        # Online is not enough when what is online is a server from before an upgrade, or a dead Host the
        # relay still lists (#3112).
        online = host_online(address, timeout=PAIR_CHECK_SECONDS) if pair else host_online(address)
        failure = ensure_online(address) if not online or outdated(address) or recorded_gone(address) else None
    except (OSError, RemError) as error:
        failure = f"could not start co ai: {error}; run `co ai` to diagnose"
    if paired:
        return _paired(paired, failure, isinstance(failure, Notice), say)
    if isinstance(failure, Notice):
        return open_snapshot(root, launch=launch, say=say, live=failure)
    if failure:
        return open_snapshot(root, launch=launch, say=say, live=f"Live startup failed: {failure}; showing a snapshot",
                             live_startup_failed=True)
    if launch:
        webbrowser.open(url)
    result = {"page": url, "link": url, "launched": launch}
    if not LIVE_REM_SERVED:
        result["warning"] = ("O Chat does not serve this route yet (openonion/oo-chat#246); "
                             "until it is deployed the page opens as an empty chat")
    return result


def _paired(result: dict, failure, still_reachable: bool, say) -> dict:
    """The code already on screen, and whether a phone that scans it gets through."""
    if failure and not still_reachable:
        if say:
            say("This computer is not reachable yet.")
        # Only the Host can spend the code, so a scan that got no answer has not used it up.
        return {**result, "live": f"This computer is not reachable yet: {failure}. A scan now does not use up the "
                                  "code: start co ai, then scan it again within its ten minutes.",
                "live_startup_failed": True}
    if say:
        say("Ready: scan the code now.")
    return {**result, **({"live": failure} if failure else {})}


def pair_link(root: Path, url: str) -> dict:
    """The live link with a one-time code in its fragment, for a phone or browser this Host has
    never seen (#3699). Not opened here: this computer's browser is already allowed."""
    import sys
    from ..terminal_qr import terminal_qr
    from .pairing import PAIR_TTL, mint

    link = f"{url}#pair={mint(root)}"
    print(terminal_qr(link, border=2), file=sys.stderr, end="")
    return {"page": url, "link": link, "launched": False,
            "pair": (f"Open this link on the phone or browser to allow it; it works once, "
                     f"for {PAIR_TTL // 60} minutes, and makes that browser an administrator of this Host")}


if __name__ == "__main__":  # the detached rebuild started by _spawn_refresh
    main(sys.argv[1:])
