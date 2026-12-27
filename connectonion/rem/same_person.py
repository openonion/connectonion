"""One person on two pages (#2724): code finds similar pages, a model decides.

The map makes a page per address, so a person who writes from two addresses,
or under a nickname, can become two pages with their facts split between them.
Code cannot tell one person from two who share a name, or from an assistant
whose address sits on someone's Email line. So code only finds pairs that look
alike -- a name or alias in common, one name inside the other, or an address
one page lists that the other was made from -- and a model reads both pages,
their own mail and authorized WeChat originals, then answers
yes or no. Yes folds the less written page into the more written one
(`merge.merge_into`); no keeps both. Every answer is kept in
`.state/same-person.json`, so a pair is asked once -- or once more when a "no"
given on a name is outgrown by a shared address (#3537, see `_due`).
"""

from __future__ import annotations

import json
import re
from datetime import timedelta
from pathlib import Path

from .files import WRITE_WAIT_SECONDS, Notebook, RemError, maintenance_lock, read_json, state_path, write_json
from .service import notebook_today

SKILL = "rem-same-person"
VERDICTS = "same-person.json"
# How a pair tied by an address, not a name, is explained; a verdict given without it can be outgrown.
ADDRESS_TIE = "one page lists "
# Pairs judged per daily run: one model call each.
PAIRS_PER_RUN = 2
NEW_PAIRS_PER_RUN = 10
# Each page's own mail shown to the judge: enough to see how they write.
MAILS_PER_PAGE = 6
MAIL_CHARS = 1500
WECHAT_PER_PAGE = 6
WECHAT_READ_SECONDS = 45
WECHAT_IDENTITY = "verified through WeChat"
ROLES = ["their own", "assistant or delegate", "shared or family mailbox", "team or role inbox",
         "colleague or relative", "none shared", "unclear", WECHAT_IDENTITY]
SCHEMA = {"type": "object", "properties": {
    "same": {"type": "boolean"}, "address_role": {"type": "string", "enum": ROLES},
    "reason": {"type": "string"}, "wechat_sources": {"type": "array", "items": {"type": "string"}}},
    "required": ["same", "address_role", "reason", "wechat_sources"], "additionalProperties": False}


def _names(person: dict) -> set[str]:
    """The title and aliases as name strings; an address or Unknown is no name."""
    names = {person["title"], *(inner for inner in re.findall(r"\(([^()]*)\)", person["title"])),
             *person["aliases"]}
    return {re.sub(r"\s*\([^()]*\)|\s*\[W?\d+\]", "", name).strip().casefold() for name in names
            if name and "@" not in name and name.strip().casefold() != "unknown"} - {""}


def _alike(one: dict, other: dict) -> str:
    """Why two roster entries may be one person, or '' when nothing ties them."""
    mine, theirs = _names(one), _names(other)
    if mine & theirs:
        return "same name: " + sorted(mine & theirs)[0]
    words = {word for name in mine for word in re.findall(r"\w+", name) if len(word) > 1}
    other_words = {word for name in theirs for word in re.findall(r"\w+", name) if len(word) > 1}
    if words and other_words and (words <= other_words or other_words <= words):
        return "one name inside the other"
    return ""


def _words(names: set[str]) -> set[str]:
    return {word for name in names for word in re.findall(r"\w+", name) if len(word) > 1}


def _close(roster: list[dict], mapped: dict) -> list[tuple[int, int]]:
    """The index pairs (i < j) that can tie at all, in roster order, without comparing every pair.

    A pair ties only through a shared name, one name's words all inside the other's, or an address one page
    lists that the other was made from. So each page meets the pages sharing one of its names, the pages
    holding its rarest word (a subset holds every word of the smaller set) and the page its addresses map
    to. Same pairs as the full sweep; with every WeChat friend on a page (~1.8k people, #3347) the full
    sweep was 1.6M comparisons on every status and page build.
    """
    from collections import defaultdict
    names = [_names(person) for person in roster]
    words = [_words(found) for found in names]
    by_name, by_word = defaultdict(set), defaultdict(set)
    for i in range(len(roster)):
        for name in names[i]:
            by_name[name].add(i)
        for word in words[i]:
            by_word[word].add(i)
    where = {person["path"]: i for i, person in enumerate(roster)}
    close = set()
    for i, person in enumerate(roster):
        near = set().union(*(by_name[name] for name in names[i])) if names[i] else set()
        if words[i]:
            near |= by_word[min(words[i], key=lambda word: (len(by_word[word]), word))]
        near |= {where[mapped[email.casefold()]] for email in person["emails"]
                 if mapped.get(email.casefold()) in where}
        close.update((min(i, j), max(i, j)) for j in near if j != i)
    return sorted(close)


def candidates(root: Path, *, uninvestigated: bool | None = None) -> list[dict]:
    """Pairs of people pages that look alike and have not been judged, by code alone."""
    from .merge import _follow, aliases
    state = read_json(state_path(root, "map.json"), {})
    owner = (state.get("owner") or {}).get("record")
    folded = aliases(root)
    # map.json keeps the page an address was first mapped to; a fold since then moved that
    # address's person into another page, and an address tied to an archived page ties nothing (#3537).
    mapped = {address.casefold(): _follow(folded, row["record"]) for row in state.get("people", [])
              if row.get("record") for address in row.get("addresses") or [row.get("address") or ""] if address}
    judged = read_json(state_path(root, VERDICTS), {})
    wechat = _wechat_activity(root)
    roster = [person for person in Notebook(root).people() if person["path"] != owner and person["path"] not in folded]
    new = {person["path"] for person in roster
           if uninvestigated is not None and "· not investigated yet" in Notebook(root).read(person["path"])}
    pairs = {}
    for i, j in _close(roster, mapped):
        one, other = roster[i], roster[j]
        key = "|".join(sorted([one["path"], other["path"]]))
        shared = [email for email in one["emails"] if mapped.get(email.casefold()) == other["path"]] + [
            email for email in other["emails"] if mapped.get(email.casefold()) == one["path"]]
        why = (f"{ADDRESS_TIE}{shared[0]}, the address the other was made from" if shared else "") \
            or _alike(one, other)
        has_new = one["path"] in new or other["path"] in new
        chat_at = max((wechat.get(handle.casefold(), "") for person in (one, other)
                       for handle in person["aliases"]), default="")
        if why and (uninvestigated is None or has_new == uninvestigated) and _due(root, judged.get(key), why, chat_at):
            pairs[key] = {"pages": key.split("|"), "why": why, **({"wechat_at": chat_at} if chat_at else {})}
    return list(pairs.values())


def current_pair(root: Path, pair: dict) -> bool:
    """Caller holds the lock: both original pages must still be independent pages."""
    from .merge import aliases
    folded, notebook = aliases(root), Notebook(root)
    return all(record not in folded and notebook.exists(record) for record in pair["pages"])


def _skipped(pair, usage=None, say=lambda text: None, *, asked=False):
    reason = "a page vanished or is already an alias"
    say(f"Skipping same-person pair {' and '.join(pair['pages'])}: {reason}")
    return {**pair, "outcome": "skipped", "reason": reason, "usage": usage, "changed": [],
            "runner_attempts": int(asked)}


def _wechat_subscription(root: Path) -> dict:
    from .service import subscriptions

    sub = subscriptions(root).get("wechat", {})
    return {**{key: sub.get(key) for key in ("enabled", "consented", "since")},
            "chats": sorted(sub.get("chats") or [])}


def _wechat_activity(root: Path, sub=None) -> dict[str, str]:
    from .chat import EVERY_PERSON, _one_to_one
    from .onboard import ACTIVITY

    activity = read_json(state_path(root, ACTIVITY), {})
    if not activity:
        return {}
    sub = _wechat_subscription(root) if sub is None else sub
    if not (sub.get("enabled") and sub.get("consented")):
        return {}
    chosen = set(sub.get("chats") or [])
    return {handle.casefold(): row["last"] for handle, row in activity.items()
            if row.get("last") and row.get("received", row.get("mine") is False)
            and row["last"] >= (sub.get("since") or "")
            and _one_to_one(handle) and (EVERY_PERSON in chosen or handle in chosen)}


def _due(root: Path, verdict: dict | None, why: str = "", wechat_at: str = "") -> bool:
    """Never judged, a judgement that failed before today, or an answer the pages have outgrown.

    An answer is kept for the evidence it was shown. A "no" given while the pair shared only a name
    is asked once more when one page now lists the address the other was made from (#3537: a chat
    stub judged a stranger later had her address written onto it, and the old "no" kept her on two
    pages). The new answer is stored with the address reason, so the pair is not asked a third time.
    """
    from .catchup import key, number
    if verdict and verdict.get("undone"):
        return False
    if verdict and "same" in verdict:
        can_add_chat = (not verdict["same"] and verdict.get("address_role") in (None, "none shared", "unclear")
                        and bool(wechat_at) and not verdict.get("wechat_at")
                        and verdict.get("wechat_attempted_on") != notebook_today(root).isoformat())
        return (why.startswith(ADDRESS_TIE) and not str(verdict.get("why", "")).startswith(ADDRESS_TIE)
                or can_add_chat)
    if verdict and number(root) is not None:
        return "same" not in verdict and verdict.get('failed_night') != key(root, notebook_today(root))
    return not verdict or ("same" not in verdict and verdict.get("failed", "") < notebook_today(root).isoformat())


def keep_apart(root: Path, one: str, other: str) -> None:
    """The owner undid this merge: the pair is never asked again. Caller holds the lock."""
    verdicts = read_json(state_path(root, VERDICTS), {})
    pair = "|".join(sorted([one, other]))
    verdicts[pair] = {**verdicts.get(pair, {}), "same": False, "undone": notebook_today(root).isoformat(),
                      "reason": "the owner undid this merge"}
    write_json(state_path(root, VERDICTS), verdicts)


def _own_mail(root: Path, record: str, emails: list[str]) -> list[dict]:
    """The page's own words: mail sent from its addresses, newest first."""
    from .mail_archive import person_material
    found = person_material(root, record, handles=emails)
    addresses = {email.casefold() for email in emails}
    items = [item for rows in (found[0].values() if found else []) for item in rows
             if any(address in str(item["speaker"]).casefold() for address in addresses)]
    items.sort(key=lambda item: item["timestamp"], reverse=True)
    return [{"from": item["speaker"], "to": item["participants"]["to"], "date": item["timestamp"],
             "subject": item["subject"], "text": item["text"][:MAIL_CHARS]} for item in items[:MAILS_PER_PAGE]]


def _own_wechat(root: Path, people: list[dict], sub: dict) -> tuple[list[list[dict]], str]:
    """Originals authored by either counterpart in authorized direct chats."""
    from ..useful_tools.bounded_fs import _bounded
    from .chat import _one_to_one, wechat_window
    from .service import MAX_LOOKBACK_DAYS, now

    known = _wechat_activity(root, sub)
    chosen = {handle.casefold() for handle in sub.get("chats") or []}
    handles = [{h.casefold() for h in person["aliases"] if _one_to_one(h)
                and (h.casefold().startswith("wxid_") or h.casefold() in known or h.casefold() in chosen)}
               for person in people]
    if not any(handles) or not (sub.get("enabled") and sub.get("consented")):
        return ([[] for _ in people], "")
    start = now() - timedelta(days=MAX_LOOKBACK_DAYS["wechat"])
    try:
        rows = _bounded("reading WeChat identity evidence", Path.home(), WECHAT_READ_SECONDS,
                        lambda: wechat_window(sub, start, handles=set.union(*handles), counterpart_only=True))
    except (RemError, OSError):
        return ([[] for _ in people], "The authorized WeChat archive could not be read for this decision.")
    originals = []
    for index, own in enumerate(handles):
        opposite = {email.casefold() for i, person in enumerate(people) if i != index for email in person["emails"]}
        matches = (row for row in reversed(rows) if row["correspondent"].casefold() in own)
        selected = sorted(matches, key=lambda row: not any(email in row["text"].casefold() for email in opposite))
        originals.append([{**{key: row[key] for key in ("correspondent", "timestamp", "source")},
                           "text": row["text"][:MAIL_CHARS]} for row in selected[:WECHAT_PER_PAGE]])
    return originals, ""


def _pages(root: Path, pair: dict, wechat_scope=None) -> list[dict]:
    notebook = Notebook(root)
    roster = {person["path"]: person for person in notebook.people()}
    people = [roster[record] for record in pair["pages"]]
    scope = _wechat_subscription(root) if wechat_scope is None else wechat_scope
    originals, note = _own_wechat(root, people, scope)
    return [{"record": person["path"], "page": notebook.read(person["path"]),
             "own_mail": _own_mail(root, person["path"], person["emails"]), "own_wechat": messages,
             **({"wechat_coverage": note} if note else {})}
            for person, messages in zip(people, originals)]


def _wechat_ids(pages: list[dict]) -> list[str]:
    return sorted({item["source"] for page in pages for item in page["own_wechat"]})


def _wechat_task(pages: list[dict], scope: dict) -> dict:
    stamps = [item["timestamp"] for page in pages for item in page["own_wechat"]]
    return {"wechat_sources": _wechat_ids(pages), "wechat_scope": scope,
            "wechat_oldest": min(stamps, default="")}


def _scope_allows_packet(root: Path, task: dict) -> bool:
    from .source import timestamp

    current = _wechat_subscription(root)
    previous = task["wechat_scope"]
    # The default lookback moves with the clock, even without any config change.
    # Recheck the actual messages rather than comparing two rolling timestamps.
    return (current["enabled"] and current["consented"] and current["chats"] == previous["chats"]
            and (not current["since"] or timestamp(task["wechat_oldest"]) >= timestamp(current["since"])))


def packet(root: Path, pair: dict, *, directory=None, pages=None) -> str:
    """The skill, then both pages and each one's own mail and WeChat originals."""
    from ..skills_catalog import useful_skills_dir

    pages = _pages(root, pair) if pages is None else pages
    skill = (useful_skills_dir() / SKILL / "SKILL.md").read_text(encoding="utf-8")
    if directory is not None:
        from .runner import readable_material
        write_json(directory / "material.json", pages, readable=True)
        (directory / "material.md").write_text(readable_material([
            {**{key: value for key, value in page.items() if key != "page"}, "text": page["page"]}
            for page in pages]), encoding="utf-8")
        return skill + f"\nWhy code put them side by side: {pair['why']}\nRead {directory / 'material.md'} in pieces with sed/rg."
    return skill + "\n\n---\n\nWhy code put them side by side: " + pair["why"] + "\n\n" + json.dumps(
        pages, ensure_ascii=False, indent=1)


def _verdict(result: dict) -> dict:
    from .runner import RunFailed
    try:
        # Codex returns the schema's JSON; a Claude Code turn may put a fence or a sentence around it.
        text = str(result["result"])
        answer = json.loads(text[text.find("{"):text.rfind("}") + 1])
    except json.JSONDecodeError as error:
        raise RunFailed("Same-person judgement returned invalid JSON", result.get("usage")) from error
    if not isinstance(answer, dict) or not isinstance(answer.get("same"), bool) or not isinstance(answer.get("address_role"), str):
        raise RunFailed("Same-person judgement returned an invalid answer", result.get("usage"))
    return answer


def judge(root: Path, config: dict, *, run=None, limit: int = PAIRS_PER_RUN, say=lambda text: None,
          uninvestigated: bool | None = None) -> list[dict]:
    """Ask about up to `limit` pairs; fold the ones answered yes. Returns one row per pair asked."""
    from .inquiry import stage_config
    from .runner import RunFailed, run_claim_task
    run = run or run_claim_task
    config = stage_config(root, config, "same-person")
    rows = []
    for _ in range(limit):
        # Found again after every answer: a fold removes a page that later pairs named.
        with maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
            pair = next(iter(candidates(root, uninvestigated=uninvestigated)), None)
        if not pair:
            break
        say(f"Same person? {pair['pages'][0]} and {pair['pages'][1]}")
        with maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
            if not current_pair(root, pair):
                rows.append(_skipped(pair, say=say))
                continue
            scope = _wechat_subscription(root)
            pages = _pages(root, pair, scope)
            prompt = packet(root, pair, pages=pages)
        workspace = state_path(root, "same-person")
        workspace.mkdir(parents=True, exist_ok=True)
        try:
            result = run(workspace, prompt, config, "same-person")
            row = check({"root": str(root), "pair": pair, **_wechat_task(pages, scope)}, result, say=say)
        except RunFailed as error:
            # Asked again tomorrow, so a pair that keeps failing does not hold back
            # the pairs behind it every run (#2741).
            rows.append(_failed(root, pair, error))
            continue
        rows.append(row)
    return rows


def prepare(root, pair, *, directory):
    output = directory / "candidate.json"
    scope = _wechat_subscription(root)
    pages = _pages(root, pair, scope)
    prompt = packet(root, pair, directory=directory, pages=pages).replace("Do not edit any file.", "Read the supplied material with tools; do not edit notebook pages.", 1)
    return {"root": str(root), "pair": pair, "candidate": str(output),
            **_wechat_task(pages, scope),
            "before": {record: Notebook(root).read(record) for record in pair["pages"]},
            "prompt": prompt + f"\nWrite only the JSON answer to {output}."}


def prepare_verdict(task, result, *, say=lambda text: None):
    from .merge import prepare_merge, weight
    from .runner import RunFailed
    root, pair = Path(task["root"]), task["pair"]
    verdicts = read_json(state_path(root, VERDICTS), {})
    if not current_pair(root, pair):
        return {"merge": None, "verdicts": verdicts,
                "result": _skipped(pair, result.get("usage"), say, asked=True)}
    answer = _verdict(result)
    allowed = set(task.get("wechat_sources", []))
    cited = answer.get("wechat_sources", [])
    valid_chat = (isinstance(cited, list) and bool(cited)
                  and all(isinstance(source, str) and source in allowed for source in cited))
    if allowed and not _scope_allows_packet(root, task):
        raise RunFailed("WeChat approval changed; prepare a new same-person decision", result.get("usage"))
    if answer["same"] and answer["address_role"] == WECHAT_IDENTITY and not valid_chat:
        raise RunFailed("WeChat merge needs the short evidence IDs supplied in own_wechat", result.get("usage"))
    answer["wechat_sources"] = sorted(set(cited)) if valid_chat else []
    answer["same"] = answer["same"] and (answer["address_role"] == "their own"
                                        or answer["address_role"] == WECHAT_IDENTITY and valid_chat)
    row = {**pair, **answer, "date": notebook_today(root).isoformat(), "usage": result.get("usage")}
    if not allowed and row.pop("wechat_at", ""):
        row["wechat_attempted_on"] = row["date"]
    notebook, merge = Notebook(root), None
    if answer["same"]:
        kept, old = sorted(pair["pages"], key=lambda record: (weight(notebook.read(record)), record), reverse=True)
        merge = prepare_merge(notebook, kept, old, "same person: " + answer["reason"][:200])
        row["kept"] = kept
    verdicts["|".join(pair["pages"])] = {key: row[key] for key in
                                       ("why", "same", "address_role", "reason", "date", "wechat_at",
                                        "wechat_attempted_on", "wechat_sources")
                                       if key in row}
    return {"merge": merge, "verdicts": verdicts,
            "result": {**row, "changed": [row["kept"]] if row.get("kept") else []}}


def promote_verdict(root, plan):
    from .merge import promote_merge
    if plan["merge"]:
        promote_merge(Notebook(root), plan["merge"])
    write_json(state_path(root, VERDICTS), plan["verdicts"])
    return plan["result"]


def check(task, result, *, lock_held=False, say=lambda text: None):
    from contextlib import nullcontext
    root = Path(task["root"])
    with nullcontext() if lock_held else maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        return promote_verdict(root, prepare_verdict(task, result, say=say))


def _failed(root: Path, pair: dict, error: Exception) -> dict:
    from .catchup import key
    with maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        verdicts = read_json(state_path(root, VERDICTS), {})
        verdicts["|".join(pair["pages"])] = {"why": pair["why"], "failed": notebook_today(root).isoformat(),
                                             "failed_night": key(root, notebook_today(root)), "error": str(error)[:300]}
        write_json(state_path(root, VERDICTS), verdicts)
    return {**pair, "outcome": "failed", "error": str(error)[:300], "usage": getattr(error, "usage", None)}
