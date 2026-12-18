"""The Facts block every page opens on: its shape, its upgrade, and what may not be lost (#2068).

The owner, many times: an investigation found too few facts, and on Corin's page
the phone number could not be found at a glance -- it was in a signature the
page never read, and "no phone appears in the material" sat in Uncertainties.
Facts are data, not prose, so they are one block with one grammar that the
validator, maintenance and the reader all read the same way:

    ## Facts
    - Email: mia.chen@harbour.example
    - Phone: +61 2 5550 0142 (work) [1]; +61 400 555 019 (mobile) [3]
    - Company: [Harbour Analytics](../orgs/harbour-analytics.md) [1]
    - Location: Unknown

- One line a field, `- <Label>: <value>`; every label of the page's kind is
  present, in the order of `FIELDS`, spelled exactly.
- An empty field is exactly `Unknown`.
- Several values are separated by `; `; each may end in a `(qualifier)`
  (work, mobile, personal) and then its citations `[n]`, numbers defined under
  `## Sources`. A value may be a Markdown link.
- Dates are `YYYY-MM-DD`. Every value is cited except the identity fields the
  map fills from addresses (`UNCITED`); an Email is checked against the mail
  instead (`page_review.verify_contacts`).

`parse(page)` returns `{label: [{"value", "qualifier", "citations"}]}` in field
order, `[]` for Unknown. A page written before 1.9.0a9 has `## Contact` with
eight of the person labels; `parse` reads it and `upgrade` rewrites it.
docs/cli/rem.md, "Facts and Insight on every page", is the user-facing contract.
"""

import re

FIELDS = {
    "people": ("Email", "Phone", "Company", "Role", "Unit", "Role in unit", "Location", "Time zone", "Links", "How we know them",
               "First contact", "Last contact", "Signing entity", "Handles", "Language", "Also known as"),
    "projects": ("Repository", "Stack", "Status", "People", "Organisation", "Started", "Last activity"),
    "orgs": ("Kind", "To you", "What they do", "Parent", "You are", "Website", "Location", "Legal entity", "Your contacts", "First contact",
             "Last contact"),
    "sessions": ("Date", "Agent", "Project", "Folder", "Session", "Turns"),
}
ORG_KINDS = ("university", "investor", "client_partner", "supplier", "community", "own_company", "personal")
UNIT_KINDS = ("faculty", "school", "department", "course", "team", "programme", "venue", "lab")
YOU_ARE = ("client", "incubatee", "partner", "alumnus", "casual staff")
REPEATABLE = ("Unit", "Role in unit")
UNCITED = ("Email", "Handles", "Also known as")
# Fields that hold several values: a value the extractor found is added beside
# the model's. Single-valued fields (a date, a role) keep the model's word.
MULTI = ("Email", "Phone", "Links", "Handles", "Also known as")
# What the extractor reads with certainty. Company and role off a signature are
# a judgement, handed to the turn but never written back by code.
RESTORABLE = ("Email", "Phone", "Links", "First contact", "Last contact")
INSIGHT_KINDS = ("Now", "Changed", "At stake", "Pattern", "Inference")
LEGACY = "Contact"
CITES = re.compile(r"((?:\s*\[W?\d+\])*)((?:\s*\[#?(?:personal|sensitive|private)\])*)\s*$", re.I)
QUALIFIER = re.compile(r"(?<!\])\s*\(([^()]+)\)$")


def kind(record: str) -> str:
    return record.split("/", 1)[0] if record.split("/", 1)[0] in FIELDS else ""


def fields(record: str) -> tuple[str, ...]:
    return FIELDS.get(kind(record), ())


def _bounds(text: str, heading: str):
    """(start of the body, end of the section) of `## heading`, or None."""
    match = re.search(rf"(?m)^## {re.escape(heading)}[ \t]*$", text)
    if not match:
        return None
    following = re.search(r"(?m)^## ", text[match.end():])
    return match.end(), match.end() + following.start() if following else len(text)


def _lines(text: str) -> dict[str, str]:
    """The raw value of each `- Label:` line in the Facts (or legacy Contact) section."""
    span = _bounds(text, "Facts") or _bounds(text, LEGACY)
    if not span:
        return {}
    found = {}
    for line in text[span[0]:span[1]].splitlines():
        match = re.match(r"^- ([^:\n]+):[ \t]*(.*)$", line)
        if match and match[1] != "Superseded":
            label = "Unit" if match[1] == "Team" else match[1]
            if label in REPEATABLE and label in found:
                found[label] += "; " + match[2].strip()
            elif label not in found:
                found[label] = match[2].strip()
    return found


def _split(value: str) -> list[str]:
    """Split on `;` outside brackets and parentheses, so a link or qualifier stays whole."""
    parts, depth, current = [], 0, ""
    for char in value:
        if char in "[(":
            depth += 1
        elif char in "])":
            depth -= 1
        if char == ";" and depth <= 0:
            parts.append(current)
            current = ""
        else:
            current += char
    return [part.strip() for part in [*parts, current] if part.strip()]


def values(raw: str) -> list[dict]:
    if not raw or raw.casefold().startswith("unknown"):
        return []
    result = []
    for part in _split(raw):
        if part.casefold().startswith("unknown"):
            continue
        part = part.rstrip(" .")   # `… [9].`: a sentence's full stop after its citation
        cites = CITES.search(part)
        body = (part[:cites.start()] + cites[2]).strip()
        qualifier = QUALIFIER.search(body)
        result.append({"value": body[:qualifier.start()].strip() if qualifier else body,
                       "qualifier": qualifier[1].strip() if qualifier else "",
                       "citations": re.findall(r"\[(W?\d+)\]", cites[1])})
    # A citation covers the uncited values before it: `UNSW Founders; [UNSW](…) [12]`
    # is one claim cited once, how a real Greta candidate wrote it (2026-10-02).
    for index in range(len(result) - 2, -1, -1):
        if not result[index]["citations"]:
            result[index]["citations"] = list(result[index + 1]["citations"])
    return result


def parse(text: str, record: str = "") -> dict[str, list[dict]]:
    """Every field of the page's kind, in order; `[]` is Unknown or a missing line."""
    raw = _lines(text)
    labels = fields(record) or max(FIELDS.values(), key=lambda labels: len(set(labels) & set(raw)))
    parsed = {label: values(raw.get(label, "")) for label in labels}
    span = _bounds(text, "Facts") or _bounds(text, LEGACY)
    if span:
        for label in (*REPEATABLE, "Parent"):
            if label not in labels:
                continue
            spelling = "(?:Unit|Team)" if label == "Unit" else re.escape(label)
            lines = re.findall(rf"(?m)^- {spelling}:[ \t]*(.*)$", text[span[0]:span[1]])
            # Citation coverage stays within a line, never across independent claims.
            parsed[label] = [value for line in lines for value in values(line)]
    return parsed


def coverage(text: str, record: str) -> dict:
    parsed = parse(text, record)
    return {"filled": sum(1 for found in parsed.values() if found), "fields": len(parsed)}


def _block(record: str, raw_lines: list[str]) -> str:
    """The Facts lines in field order: a label's line with its indented continuation, then anything else."""
    owned, extra, current = {}, [], None
    for line in raw_lines:
        match = re.match(r"^- ([^:\n]{1,40}):", line)
        if match and match[1] in REPEATABLE and match[1] in owned:
            owned[match[1]].append(line)
            current = owned[match[1]]
        elif match and match[1] in fields(record) and match[1] not in owned:
            current = owned.setdefault(match[1], [line])
        elif current is not None and line.startswith((" ", "\t")) and line.strip():
            current.append(line)
        elif line.strip():
            current = None
            extra.append(line)
    out = [line for label in fields(record) for line in owned.get(label, [f"- {label}: Unknown"])]
    return "\n".join(out + extra)


def _unit_roles(text: str) -> str:
    """Qualify adjacent bare unit roles before field ordering separates the pairs."""
    span = _bounds(text, "Facts") or _bounds(text, LEGACY)
    if not span:
        return text
    current, lines = "", []
    for line in text[span[0]:span[1]].splitlines(keepends=True):
        unit = re.match(r"^- (?:Unit|Team):[ \t]*(.*)$", line)
        role = re.match(r"^- Role in unit:[ \t]*(.*)$", line)
        if unit:
            found = values(unit[1])
            current = found[0]["value"] if len(found) == 1 and re.fullmatch(r"\[\[orgs/[^\]]+\]\]|\[[^\]]+\]\([^)]+\)", found[0]["value"]) else ""
        elif role and current and values(role[1]) and not re.search(r"\[\[|\]\(", role[1]):
            line = f"- Role in unit: {current} — {role[1].rstrip()}" + ("\n" if line.endswith("\n") else "")
        lines.append(line)
    return text[:span[0]] + "".join(lines) + text[span[1]:]


def upgrade(record: str, text: str, insight: str = "- Unknown") -> str:
    """Bring a page to the Facts shape: rename a legacy `## Contact`, normalize
    missing values to `Unknown`, add a missing Facts section or label, and give a
    person or project page its Insight section. A page already in shape is returned as is."""
    labels = fields(record)
    if kind(record) == "people":
        text = _unit_roles(text)
        text = re.sub(r"(?m)^- Team:", "- Unit:", text)
    if not labels:
        return text
    if _bounds(text, "Facts") is None and _bounds(text, LEGACY) is not None:
        text = re.sub(rf"(?m)^## {LEGACY}[ \t]*$", "## Facts", text, count=1)
    span = _bounds(text, "Facts")
    if span is None:
        after = _bounds(text, "Domains") if kind(record) == "orgs" else None
        first = re.search(r"(?m)^## ", text)
        at = after[1] if after else first.start() if first else len(text)
        text = text[:at].rstrip("\n") + "\n\n## Facts\n" + _block(record, []) + "\n\n" + text[at:].lstrip("\n")
    else:
        body = text[span[0]:span[1]]
        original = body
        for label in labels:
            plain = rf"(?m)^{re.escape(label)}:[ \t]*(.*)$"
            if re.search(plain, body):
                body = re.sub(rf"(?m)^- {re.escape(label)}:[ \t]*Unknown[ \t]*\n?", "", body)
                body = re.sub(plain, rf"- {label}: \1", body)
        # 2026-10-16 trial: `Company: Unknown; email domain: student.unsw.edu.au [8]`
        # is missing data; everything after Unknown is commentary, even after a semicolon.
        body = re.sub(r"(?mi)^(- [^:\n]{1,40}:[ \t]*)Unknown\b[^\n]*$", r"\1Unknown", body)
        present = set(re.findall(r"(?m)^- ([^:\n]{1,40}):", body))
        if body != original or not set(labels) <= present:
            block = _block(record, body.strip("\n").splitlines())
            text = text[:span[0]] + "\n" + block + "\n\n" + text[span[1]:].lstrip("\n")
    if kind(record) in ("people", "projects") and _bounds(text, "Insight") is None:
        end = _bounds(text, "Facts")[1]
        text = text[:end].rstrip("\n") + "\n\n## Insight\n" + insight + "\n\n" + text[end:].lstrip("\n")
    return text


def _digits(value: str) -> str:
    return re.sub(r"\D", "", value)[-9:]


def _on_page(row: dict, text: str) -> bool:
    # 2026-10-20 trial: the same date in Last contact must not leave First contact Unknown.
    if row["field"] in ("First contact", "Last contact"):
        return any(v["value"] == row["value"] for v in values(_lines(text).get(row["field"], "")))
    text = text.partition("\n## Sources\n")[0]   # a source's date is not a contact date
    if row["field"] == "Phone":
        return _digits(row["value"]) in {_digits(m) for m in re.findall(r"\+?\d[\d\s().-]{6,}\d", text)}
    return row["value"].casefold().rstrip("/") in text.casefold()


def _source_number(text: str, source: str) -> str | None:
    from .reader_model import SOURCE
    tail = text.partition("\n## Sources\n")[2]
    return next((number for number, identity in SOURCE.findall(tail)
                 if identity == source and number.isdecimal()), None)


def _cite(text: str, row: dict) -> tuple[str, str]:
    """The number of the Sources entry for this row's source, adding one if the page has none."""
    head, marker, tail = text.partition("\n## Sources\n")
    number = _source_number(text, row["source"])
    if number:
        return text, number
    number = str(max([int(n) for n in re.findall(r"\[(\d+)\]", text)] or [0]) + 1)
    entry = f"- [{number}] {row['source']} — {row['date']}\n"
    if not marker:
        return text.rstrip("\n") + "\n\n## Sources\n" + entry, number
    after = re.search(r"(?m)^(?:## |Investigation:)", tail)
    sources, rest = (tail[:after.start()], tail[after.start():]) if after else (tail, "")
    sources = re.sub(r"(?m)^- \(none yet\)\n?", "", sources).rstrip("\n")
    return head + marker + (sources + "\n" if sources else "") + entry + ("\n" + rest if rest else ""), number


def _correct_contact_date(text: str, row: dict) -> str:
    """A bare date citing this exact mail uses its extracted notebook-calendar day."""
    if row["field"] not in ("First contact", "Last contact"):
        return text
    span = _bounds(text, "Facts") or _bounds(text, LEGACY)
    if not span:
        return text
    line = re.search(rf"(?m)^- {re.escape(row['field'])}:[ \t]*(.*)$", text[span[0]:span[1]])
    if not line:
        return text
    current = values(line[1])
    number = _source_number(text, row["source"])
    if (len(current) != 1 or not number or current[0]["citations"] != [number]
            or current[0]["qualifier"] or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", current[0]["value"])
            or current[0]["value"] == row["value"]):
        return text
    start, end = span[0] + line.start(), span[0] + line.end()
    return text[:start] + f"- {row['field']}: {row['value']} [{number}]" + text[end:]


def drop_uncited(record: str, text: str, original: str = "") -> tuple[str, list[str]]:
    """A new fact value with no citation goes, instead of refusing the page for it.

    "A sentence you cannot number is not kept" applies to a field too. Refused
    whole, a real Greta investigation was paid for twice (217k, then 144k input
    tokens) for one uncited line. A value the page already carried, and the
    map's own identity fields, stay as they are. Returns the page and the labels touched.
    """
    before = parse(original, record) if original else {}
    touched = []
    for label in fields(record):
        if label in UNCITED:
            continue
        carried = {v["value"] for v in before.get(label, [])}
        def keep(match):
            parts, found = _split(match[1]), values(match[1])
            if len(parts) != len(found):
                return match[0]
            kept = [part for part, v in zip(parts, found) if v["citations"] or v["value"] in carried]
            if len(kept) != len(parts) and label not in touched:
                touched.append(label)
            return f"- {label}: {'; '.join(kept) or 'Unknown'}"
        text = re.sub(rf"(?m)^- {re.escape(label)}:[ \t]*(.*)$", keep, text)
    return text, touched


def identity_sentence(record: str, text: str) -> str:
    """Who a person is, from their own cited Role and Company: `Greta is Events Coordinator at UNSW Founders [4].`"""
    found = parse(text, record)
    role, company = (found.get("Role") or [None])[0], (found.get("Company") or [None])[0]
    if kind(record) != "people" or not role or not role["citations"]:
        return ""
    name = text.partition("\n")[0].lstrip("# ").strip()
    at = f" at {company['value']}" if company and company["citations"] else ""
    cites = sorted({*role["citations"], *(company["citations"] if at else [])}, key=lambda n: int(n.lstrip("W")))
    return f"{name} is {role['value']}{at} " + "".join(f"[{n}]" for n in cites) + "."


def drop_foreign_labels(record: str, text: str, original: str = "") -> tuple[str, list[str]]:
    """A Facts line whose label the page shape does not have goes; one the page already had stays.

    Emrys Brandt (2026-10-15) gained "- First recorded contact: 2026-09-22 [3]"
    beside "- First contact: Unknown". The roster reads only the shape's labels,
    so the line was a second answer nobody would see in the right place.
    """
    span, labels = _bounds(text, "Facts"), fields(record)
    if not span or not labels:
        return text, []
    kept = set(_lines(original)) if original else set()
    body, dropped = [], []
    for line in text[span[0]:span[1]].splitlines(keepends=True):
        label = re.match(r"^- ([^:\n]{1,40}):", line)
        if label and label[1] not in labels and label[1] not in kept and label[1] not in (LEGACY, "Superseded"):
            dropped.append(label[1])
            continue
        body.append(line)
    return text[:span[0]] + "".join(body) + text[span[1]:], dropped


def keep_extracted(record: str, text: str, rows: list[dict]) -> tuple[str, list[dict]]:
    """Put back a certain fact the extractor found that appears nowhere on the page.

    Only into an `Unknown` field, or beside the model's values in a field that
    holds several. A bare contact date citing the exact extracted original uses
    its notebook-calendar day; other interpretations stay. Returns the page and
    the rows restored or corrected.

    A phone or address comes back only when the subject sent the mail and it is
    theirs (`own`: their From line, or their own signed block). Restoring every
    extracted number made one bad read certain: a facilities manager's mobile
    came back onto Petra's page after the turn had left it off (contacts audit P1, #2348).
    """
    restored = []
    for row in rows:
        if row["field"] not in RESTORABLE or row["field"] not in fields(record):
            continue
        if row["field"] in ("Phone", "Email") and not row.get("own"):
            continue
        corrected = _correct_contact_date(text, row)
        if corrected != text:
            text = corrected
            restored.append(row)
            continue
        if _on_page(row, text):
            continue
        line = re.search(rf"(?m)^- {re.escape(row['field'])}:[ \t]*(.*)$", text)
        if not line or (values(line[1]) and row["field"] not in MULTI):
            continue
        text, number = _cite(text, row)
        line = re.search(rf"(?m)^- {re.escape(row['field'])}:[ \t]*(.*)$", text)
        value = row["value"] + (f" ({row['qualifier']})" if row.get("qualifier") else "") + f" [{number}]"
        joined = f"{line[1]}; {value}" if values(line[1]) else value
        text = text[:line.start()] + f"- {row['field']}: {joined}" + text[line.end():]
        restored.append(row)
    return text, restored


# A spelling the page itself says is wrong: "周泽楷 (corrected by Corin)" sat in
# Corin's Also known as after he wrote "我中文名字是周泽凯 不是周泽楷" (contacts audit A1).
REJECTED_NAME = re.compile(r"\b(?:corrected|wrong|incorrect|misspel\w*|typo|rejected)\b|not (?:his|her|their) name"
                           r"|不是", re.I)


def names_not_addresses(record: str, text: str, original: str = '') -> str:
    """Also known as holds names they answer to; an address there only repeats the Email line.

    The map once seeded every handle into it, and a turn copies the Email line
    across, so the reader showed Corin's address three times (1.9.2b3 review).
    A half address (`name@gmail`) goes too, and a spelling marked as one they rejected.
    """
    if kind(record) != "people":
        return text
    match = re.search(r"(?m)^- Also known as:[ \t]*(.*)$", text)
    if not match:
        return text
    parts = _split(match[1])
    carried = {value['value'] for value in parse(original, record)['Also known as']}
    names = [part for part in parts if not REJECTED_NAME.search(part)
             and ("@" not in part or any(value['value'] in carried for value in values(part)))]
    if names == parts:
        return text
    return text[:match.start(1)] + ("; ".join(names) or "Unknown") + text[match.end(1):]
