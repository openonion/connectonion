"""The captured choices the nightly abstraction reads, with their original citations."""

import hashlib
import json
import re

from .files import Notebook, _readable_json, read_json, state_path, write_json
from .page_review import QUOTE, _quote_bindings, _quoted_in

# Twenty lets an older notebook catch up while keeping each slice's review bounded.
NIGHT_PAGE_LIMIT = 20


# Where captured choices live. Mail and chats reach the notebook as person pages, whose
# choices are dated `History` lines; until #2997 Abstract read only sessions and
# projects, so a choice the owner made by mail or chat was never offered to it.
# Only lines carrying the owner's own bound quote are offered (`_eligible_lines`).
CAPTURED_SECTIONS = (("sessions", "Decisions"), ("projects", "Key decisions"), ("people", "History"))

# A rule the owner states for every future case is filed by Investigate as its own dated,
# quoted line under `## Stated rules` on the person or project page (#2997). Until then the
# skill said a stated rule "is a principle" and Maintain told the agent to put it in
# principles/ or "in your reply"; a page writer cannot write principles/, so the rule was
# lost: a full real run found stated rules in 2 of 150 History lines. Its lines join the
# captured body after the page's choices, marked, so Abstract reads them on the
# stated-principle path and a page without them keeps the same digest and line ids.
STATED_RULES = "Stated rules"
STATED_MARK = "Stated rule — "
STATED_CATEGORIES = ("people", "projects")
# The owner's own words say the rule holds beyond today (the measurement's rule-word test).
RULE_WORDING = re.compile(r'(?i)\b(?:always|never|from now on|going forward|as a rule|policy|every time|whenever|must)\b'
                          r'|以后|今后|一律|统一|都要|都按|必须|不要再|原则|规则|默认|每次')
EMPTY = r'[-*\s]*(?:Unknown|None(?: yet)?|No decisions(?: yet)?|No stated rules(?: yet)?)[.!]?'


def _section(text, heading):
    section = re.search(rf'(?ms)^## {heading}[ \t]*\n(.*?)(?=^## |^Investigation:|\Z)', text)
    body = section[1].strip() if section else ''
    return '' if re.fullmatch(EMPTY, body, re.I) else body


def stated_lines(text):
    """A page's `## Stated rules` lines, each marked so the packet says what it is."""
    lines = (re.sub(r'^[-*]\s*', '', line.strip()) for line in _section(text, STATED_RULES).splitlines())
    return ''.join(f"- {STATED_MARK}{line}\n" for line in lines if line)


def _sections(notebook):
    for category, heading in CAPTURED_SECTIONS:
        for record in notebook.list(category):
            text = notebook.read(record)
            body = _section(text, heading)
            stated = stated_lines(text) if category in STATED_CATEGORIES else ''
            body = (body + '\n' + stated if body else stated).strip()
            if not body:
                continue
            sources = text.partition('\n## Sources\n')[2]
            if category == "sessions":
                body, sources = _session_bindings(body, sources, text)
            yield record, heading, body, sources


def _session_bindings(body, sources, text):
    """Recover legacy session citations only from owner turns retained on the page."""
    from .reader_model import SOURCE, session_detail
    if SOURCE.search(sources):
        return body, sources
    turns = session_detail(text, private=True)["session_messages"]
    numbers, lines = {}, []
    for line in body.splitlines(keepends=True):
        for quote in reversed(list(QUOTE.finditer(line))):
            stamp = re.search(r'\((\d{2}:\d{2})\)', line[quote.end():])
            matches = {turn["source"] for turn in turns if turn["role"] == "user" and turn.get("source")
                       and (not stamp or turn["time"].endswith(stamp[1]))
                       and _quoted_in(quote[1], turn["text"])}
            if len(matches) == 1:
                source = next(iter(matches))
                number = numbers.setdefault(source, len(numbers) + 1)
                line = line[:quote.end()] + f" [{number}]" + line[quote.end():]
        lines.append(line)
    definitions = "\n".join(f"- [{number}] {source}" for source, number in numbers.items())
    return ''.join(lines), sources + '\n' + definitions


def _owner_supported(root, words, binding):
    """Use the unchanged original-author check before spending a model turn."""
    from .decision_authorship import review
    ids = sorted(binding)
    text = f'“{words}” ' + ''.join(f'[{n}]' for n in range(1, len(ids) + 1))
    text += '\n\n## Sources\n' + '\n'.join(f'- [{n}] {source}' for n, source in enumerate(ids, 1))
    return not review(root, text)[1]


def _eligible_lines(body, sources, *, root=None):
    """Keep original character offsets while selecting quotes review can bind."""
    for match in re.finditer(r'.*(?:\n|$)', body):
        if any(binding and (root is None or _owner_supported(root, words, binding))
               for words, binding in _quote_bindings(match[0] + '\n\n## Sources\n' + sources)):
            yield match


def skipped_counts(notebook):
    """Count unsupported captures once across the notebook, outside the round loop."""
    counts = {"no_quote": 0, "no_source": 0, "not_owner": 0}
    for record, _, body, sources in _sections(notebook):
        # A person's History is mostly not choices: an unquoted line there is history,
        # not a capture that was missed (on a real notebook 1,547 lines would count, #2997).
        history = record.startswith("people/")
        eligible = {match.start() for match in _eligible_lines(body, sources)}
        supported = {match.start() for match in _eligible_lines(body, sources, root=notebook.root)}
        for match in re.finditer(r'.*(?:\n|$)', body):
            if match[0].strip() and match.start() not in eligible and not (history and not QUOTE.search(match[0])):
                counts["no_source" if QUOTE.search(match[0]) else "no_quote"] += 1
            elif match.start() in eligible and match.start() not in supported:
                counts["not_owner"] += 1
    from .decision_progress import counts as progress_counts
    counts['not_decision'] = progress_counts(notebook)['not_decision']
    return counts


def _captured(heading, body, sources):
    """Only definitions bound to quotes in this section belong in its packet."""
    from .reader_model import SOURCE
    full = f"## {heading}\n{body}\n\n## Sources\n{sources}"
    bound = {source for _, binding in _quote_bindings(full) if binding for source in binding}
    lines = [f"- [{match[1]}] {match[2].strip()}" for line in sources.splitlines()
             if (match := SOURCE.match(line)) and match[2].strip() in bound]
    return f"## {heading}\n{body}\n\n## Sources\n" + "\n".join(lines) + "\n"


def line_id(record, digest, start, end):
    """A short receipt name independent of packet boundaries and attempts."""
    key = json.dumps([record, digest, start, end], ensure_ascii=False)
    return 'd' + hashlib.sha256(key.encode()).hexdigest()[:12]


def _piece(heading, lines, sources, offset, budget, record, digest):
    lines = list(lines)
    # A packet ends at a whole eligible line; an oversized quote stays pending.
    while lines:
        end = offset + lines[-1].end()
        body = ''.join(f'[{line_id(record, digest, offset + match.start(), offset + match.end())}] {match[0]}'
                       for match in lines)
        text = _captured(heading, body, sources)
        if len(text) <= budget:
            return text, end
        lines.pop()
    return "", offset


def slice_key(item):
    """Only offsets and the captured section hash identify an attempted slice."""
    return {key: item[key] for key in ("record", "section_sha256", "section_start", "section_end")}


def _offered(notebook):
    from .decision_progress import recover
    return recover(notebook, read_json(state_path(notebook.root, "abstract-offered.json"), {}))


def _pending(notebook, attempted=()):
    offered = _offered(notebook)
    sections = sorted(_sections(notebook), key=lambda row: (notebook.path(row[0]).stat().st_mtime, row[0]))
    for record, heading, body, sources in sections:
        captured = _captured(heading, body, sources)
        digest = hashlib.sha256(captured.encode()).hexdigest()
        saved = offered.get(record, {})
        offset = saved.get("offset", 0) if saved.get("sha256") == digest else 0
        completed = saved.get("completed", []) if saved.get("sha256") == digest else []
        skipped = completed + [[item["section_start"], item["section_end"]] for item in attempted
                               if item["record"] == record and item["section_sha256"] == digest]
        for start, end in sorted(skipped) + [[len(body), len(body)]]:
            if start > offset:
                lines = list(_eligible_lines(body[offset:start], sources, root=notebook.root))
                if lines:
                    yield record, heading, sources, digest, offset, lines
            offset = max(offset, end)


def pending_count(notebook, *, attempted=()):
    return sum(len(lines) for *_, lines in _pending(notebook, attempted))


PAGE_CONTEXT_CHARS = 8000


def page_context(notebook, record):
    """The rest of a person page, for the alternative and the reason behind a History line (#2997).

    A History line is a dated log entry: "the user approved X" with the owner's quote. On
    2026-11-29 one real round on the owner's notebook read 20 such lines and called all 20
    not a decision; its report said the alternatives and reasons "cannot be recovered from
    this packet". For one of them the same page said, outside History, which instructions the
    chosen guide replaced and why. Session and project lines carry their why in the line;
    a person page keeps it in its lead and its Now/Changed lines. The quote is still the
    captured line (`quote_errors` reads only `text`); this is context, with its own sources."""
    from .reader_model import SOURCE
    if not record.startswith("people/"):
        return None
    page = notebook.read(record)
    body, _, sources = page.partition("\n## Sources\n")
    body = re.sub(rf'(?ms)^## (?:History|{STATED_RULES})[ \t]*\n.*?(?=^## |\Z)', '', body).strip()
    if len(body) > PAGE_CONTEXT_CHARS:
        body = body[:body.rfind("\n", 0, PAGE_CONTEXT_CHARS)].rstrip()
    cited = set(re.findall(r'\[(\d+)\]', body))
    definitions = [line for line in sources.splitlines() if (match := SOURCE.match(line)) and match[1] in cited]
    return body + ("\n\n## Sources\n" + "\n".join(definitions) if definitions else "")


def material(notebook, config=None, *, attempted=()):
    from .config import read_config
    budget = (config or read_config(notebook.root))["limits"]["input_chars_per_batch"]
    items = []
    lines_left = NIGHT_PAGE_LIMIT
    for record, heading, sources, digest, offset, lines in _pending(notebook, attempted):
        # Unsupported lines consume neither page capacity nor a model turn.
        lines = lines[:lines_left]
        text, end = _piece(heading, lines, sources, offset, budget, record, digest)
        while text:
            item = {"role": "captured-decisions", "record": record, "source": f"notebook:{record}",
                    "section_sha256": digest, "section_start": offset, "section_end": end,
                    "sources": sorted({source for _, binding in _quote_bindings(text)
                                       if binding for source in binding}), "text": text}
            context = page_context(notebook, record)
            if context:
                item["page_context"] = context
            excess = len(json.dumps(_readable_json([*items, item]), ensure_ascii=False, indent=2)) + 1 - budget
            if excess <= 0:
                break
            if items:
                return items  # Start the next section whole next slice, in oldest-first order.
            text, end = _piece(heading, lines, sources, offset, len(text) - excess, record, digest)
        if not text:
            break
        items.append(item)
        lines_left -= sum(match.end() <= end - offset for match in lines)
        if lines_left <= 0:
            break
    return items


def _complete(saved, start, end):
    """Keep successes beyond a failed gap without losing the gap's later retry."""
    completed = []
    for left, right in sorted([*saved.get("completed", []), [start, end]]):
        if left <= saved["offset"]:
            saved["offset"] = max(saved["offset"], right)
        elif completed and left <= completed[-1][1]:
            completed[-1][1] = max(completed[-1][1], right)
        else:
            completed.append([left, right])
    saved["completed"] = completed
    failures = saved.get("failures", {})
    failures.pop(f"{start}:{end}", None)
    saved.get("failure_reasons", {}).pop(f"{start}:{end}", None)
    if not failures:
        saved.pop("failures", None)


def remember_offered(root, items, *, promoted=True, night=None, reason="No passing pages", changed=None, refusals=(), report=''):
    """Checkpoint promoted lines; give up each failed line on its third attempt.

    The slice-only default remains for older callers; writers supply changed
    pages so one successful page cannot acknowledge its entire input slice.
    """
    path = state_path(root, "abstract-offered.json")
    offered = _offered(Notebook(root))
    if changed is not None:
        from .decision_progress import line_results
        results = line_results(Notebook(root), items, changed, refusals, report=report, reason=reason)
    else:
        results = ((item, {'state': 'written' if promoted else 'no_answer', 'reason': reason}) for item in items)
    deferred = []
    for item, verdict in results:
        digest = item.get("section_sha256")
        if not digest:
            continue
        saved = offered.get(item["record"], {})
        if saved.get("sha256") != digest:
            saved = {"sha256": digest, "offset": 0}
        if changed is not None:
            saved['line_progress'] = True
        saved['verdict_progress'] = True
        start, end = item.get("section_start", 0), item["section_end"]
        if saved["offset"] >= end or any(left <= start and right >= end for left, right in saved.get("completed", [])):
            continue
        saved.setdefault('verdicts', {})[f'{start}:{end}'] = verdict
        if verdict['state'] in ('written', 'merged', 'not_decision'):
            _complete(saved, start, end)
        else:
            reason = verdict.get('reason', reason)
            failures = saved.setdefault("failures", {})
            key = f"{start}:{end}"
            prior = [n for span, nights in failures.items() for n in nights
                     if int(span.split(':')[0]) <= start and int(span.split(':')[1]) >= end]
            nights = failures.setdefault(key, list(dict.fromkeys(prior)))
            if night not in nights:
                nights.append(night)
                saved.setdefault('failure_reasons', {})[key] = reason
            if len(nights) >= 3:
                given_up = saved.setdefault('given_up', [])
                given_up[:] = [row for row in given_up if (row['start'], row['end']) != (start, end)]
                given_up.append(dict(start=start, end=end, nights=nights, reason=reason))
                _complete(saved, start, end)
            else:
                deferred.append(slice_key(item))
        offered[item["record"]] = saved
    write_json(path, offered)
    return deferred


def quote_errors(text, items):
    """A lifted choice must keep a captured quote bound to the same original."""
    captured = [pair for item in items if item.get("role") == "captured-decisions"
                for pair in _quote_bindings(item["text"]) if pair[1]]
    # A captured line may cite one quote with two sources ("…” [3][4]); a page citing either is still
    # bound to that line. 2026-11-29: the first decision lifted from a person History line cited one of
    # its two and was refused. Every cited source must be one the line gave these words; whether the
    # owner wrote them is decision_authorship's check, per source.
    if any(binding and any(words == said and binding <= bound for said, bound in captured)
           for words, binding in _quote_bindings(text)):
        return []
    return ["Decision must quote the owner's words exactly as captured in Decisions, Key decisions, History or Stated rules; "
            "put the quote in the body immediately followed by its [n] and define the original source ID under ## Sources"]


def stated_rule_errors(text, items):
    """A principle from one line must quote a line in which the owner states a rule (#2997).

    The decision bar (an alternative rejected) does not apply to a stated rule, so this is
    what keeps a narrative History line ("approved the draft: “Looks good.”") from becoming
    a principle: the quoted line is a `## Stated rules` line, or the owner's quoted words
    themselves say the rule holds beyond today."""
    rules = []
    for item in items:
        if item.get("role") != "captured-decisions":
            continue
        body, _, sources = item["text"].partition("\n## Sources\n")
        for line in body.splitlines():
            rules += [(words, bound) for words, bound in _quote_bindings(line + "\n\n## Sources\n" + sources)
                      if bound and (STATED_MARK in line or RULE_WORDING.search(words))]
    if any(binding and any(words == said and binding <= bound for said, bound in rules)
           for words, binding in _quote_bindings(text)):
        return []
    return ["A principle written from one captured line must quote a line in which the owner states a rule for "
            "every future case (a Stated rules line, or the owner's words saying always, never, from now on); "
            "a one-off choice or a narrative line is not a principle unless three decisions share its reason"]
