# The REM reader's visual system

Status: in force for Projects (the three views and the project record) since #3096. The other places are
being brought onto it one at a time; `tests/unit/test_rem_reader_visual_system.py` counts what is left in
each and fails when a count goes up. When you fix a place, lower its number in that test in the same change
and update the table at the end of this page.

The reader is one HTML file, `connectonion/rem/reader.html`. Every value below is a custom property in the
token sheet at the top of that file (between `/* fuse:tokens */` and `/* /fuse:tokens */`). Nothing outside
the sheet may write a size, a family, a weight, a colour, a radius, a shadow or a duration
(`tests/unit/test_rem_reader_style_sheet.py`). This page says what each token is *for*, which a lint cannot.

## The rules a page is judged by

1. One hierarchy per screen. One thing is largest; everything else is body or smaller.
2. Type carries structure. A level is a step of the scale or a change of weight, never a new family, a box
   or a tint.
3. Colour carries meaning. Ink and its greys are the page. Green and red each mean one thing (below) and are
   never decoration.
4. Nothing a person reads is smaller than 13px, and nothing they read as a sentence or in a table is smaller
   than 15px.

## Type

Two families, both local on purpose (the reader makes no network call):

| Token | Stack | For |
|---|---|---|
| `--font` | -apple-system, BlinkMacSystemFont, "SF Pro Text", Inter, "Liberation Sans", "PingFang SC", "Hiragino Sans GB", "Noto Sans CJK SC", sans-serif | everything. Latin first, then the Chinese faces, so mixed lines share one baseline |
| `--mono` | ui-monospace, "SF Mono", Menlo, monospace | code and file paths only. A number in a table is `--font` with tabular figures, not mono |

Seven sizes:

| Token | Size | For | Leading |
|---|---|---|---|
| `--s-display` | 44px (36 on a phone) | the single display element of a screen: a count or a name | `--lh-tight` |
| `--s-head` | 24px | a page's name, a card's subject, a widget's big number | `--lh-head` |
| `--s-title` | 20px | a page's name on a phone; the head of a section that leads a page | `--lh-head` |
| `--s-lead` | 17px | the one sentence a page opens with | `--lh-read` |
| `--s-body` | 15px | sentences, table cells, a row's name. **The smallest size for a sentence or a cell** | `--lh-body`, `--lh-read` for a paragraph |
| `--s-ui` | 13px | labels, chips, column heads, a date beside a row. **The smallest size for anything read** | `--lh-ui` |
| `--s-meta` | 11px | captions only: an axis tick, a badge on an icon. Never a sentence, never a table cell | `--lh-ui` |

Five steps of leading, as unitless ratios so they scale with the size:

| Token | Ratio | For |
|---|---|---|
| `--lh-tight` | 1.05 | display |
| `--lh-head` | 1.25 | titles and heads |
| `--lh-ui` | 1.4 | a label, or a row of one line |
| `--lh-body` | 1.55 | sentences |
| `--lh-read` | 1.7 | a paragraph, and any running Chinese: Han characters fill the em box and have no descenders to borrow room from, so they need more air than Latin at the same size |

Two weights: `--w-regular` (400) and `--w-bold` (600). Bold is a name or the one thing to act on in a row;
it is not emphasis inside a sentence. No italics for Chinese.

## Spacing

A 4px grid: every gap and padding is a multiple of 4. The named steps are `--u1` 4, `--u2` 8, `--u3` 16,
`--u4` 24, `--u5` 40 and `--u6` 64; 12 and 32 are written out. Inside a row use 4, 8 or 12; between rows 12 or
16; between sections 24 or 32. A list's rows share one height so the eye can run down a column.

## Colour

| Token | Light | Meaning |
|---|---|---|
| `--canvas` | #f2f5f8 | featherlight Cold Porcelain rail surface (`B >= G >= R`, never warm cream) |
| `--paper` | #ffffff | crisp Cold Porcelain page canvas |
| `--ink` | #0d1315 | pure Obsidian ink, and the darkest step of any measure |
| `--grey` | #4f5e66 | second cool slate ink: what explains a row (a sentence under a name, a date, a column head) |
| `--pencil` | #8b99a1 | REM's inference: dashed lines and outlines. Never a text colour |
| `--rule` | #e2e8ee | crisp Cold Porcelain hairlines between rows |
| `--well` | #f2f5f8 | cool porcelain inset: an empty cell, an input, a hovered row |
| `--green` | #0d1315 | **the one primary action** of a screen (Obsidian keycap on light, porcelain on dark) |
| `--red` | #d41e63 | crisp Onion Rose-Pink for overdue items (replaces alarm red) |
| `--night` / `--night-2` | #0d1315 / #151e22 | pure unmuddied Obsidian instrument surfaces (`.night-card`, execution dock, batch bar — zero purple mud) |
| `--viridian` / `--viridian-bright` | #007a5a / #00dc96 | Lucid Viridian structural signal, active edge, and REM sleep hypnogram curve |
| `--rose-bright` | #ff5492 | `<= 1%` Rose-Pink quiet lever & dawn awakening node on Obsidian |

Pluggable skins (`#3470`) override these semantic tokens under `:root[data-skin="klein" | "onion" | "classic"]` inside `/* fuse:tokens */`, switchable in **Settings ▸ Skin** (`co-rem-skin`) or `⌘K`.

The **3D knowledge graph** is the one place hue names a kind (#3309): there every mark is a sphere, so colour does
the work shape does on the 2D map. Tag pages take the accent (`--green`, ink in light mode); the other kinds are
four desaturated colours at one lightness (OKLCH L .60 in light, .74 in dark): `--kind-people`, `--kind-orgs`,
`--kind-projects` and `--kind-notes` (sessions share the notes' grey). They are never a call to action, a one-line
legend in the map's header and a dot before each row of its side list name them, and they are read only by the
3D graph (`GRAPH_3D_TONE` and the `.gx-dot` rules); nothing else on any page may use them.

How much of something there was is said in **steps of ink, never in hue**: `--heat-0` (nothing, the well),
`--heat-1`, `--heat-2`, `--heat-3`, `--heat-4` (all of the ink). They are mixed from ink and paper, so the dark
theme follows without a second set. A strip that uses them always says in words what is counted and what a
step means.

Dark is the same names under the two theme selectors; a page never writes a dark value of its own.

### States and overlays (#3359 T1)

A state is **ink or paper at an alpha**, written once in the sheet; no rule mixes its own colour (a test fails on
any `color-mix()` outside the sheet). Dark follows because `--ink` and `--paper` flip.

| Token | Value | Use |
|---|---|---|
| `--fill-hover` | ink 4 % | a control under the pointer |
| `--fill-press` | ink 7 % | a control being pressed |
| `--fill-chip` | well 50 % on paper | a tag chip, quieter than an inset |
| `--tint-red` | red 8 % | behind a slot REM needs the owner to answer |
| `--underline` | the text colour at 55 % | a link's underline |
| `--overlay` | ink 40 % | behind the full-screen writer |
| `--veil` | paper 70 % | behind a palette or a side dialog |

## Motion (#3359 T1)

Springs, not timers. The craft is learned from Rare UI (rareui.com) and re-derived here; no code is taken from it,
since its repository has no licence. Each spring is a damped spring's step response sampled once into CSS
`linear()`:

| Token | Spring | Use |
|---|---|---|
| `--spring` | stiffness 500, damping 30 (about 6 % overshoot) | presses, toggles, a menu's pop |
| `--spring-soft` | stiffness 150, damping 28 (no overshoot) | things that rise into place: widgets, the night card, sheets |

The `--t-` durations carry the time (`--t-press` 150 ms, `--t-state` 250 ms, `--t-draw` 500 ms). With
"reduce motion" on, or 设置 ▸ 减少动态效果, every `--t-` is 0, so nothing animates; a browser test checks it.

**Next, as components migrate** (T2–T6), the sheet gains only what a rule uses: an expo-out arrival curve for
toasts, a sheet curve, the radius steps 6 / 10 / 14 / 20 / full, and the hairline/lift edge tiers. The sheet's lint
refuses a token nothing reads, so a token arrives with its first user.

## Tables and rows

- Cell text is `--s-body`. Column heads are `--s-ui` in `--grey`.
- A row is a name in bold and at most one sentence in grey. What does not fit in a sentence belongs on the
  record, not in the row.
- Numbers use tabular figures and align right; words align left.
- Status is a word. A dot or a shade may repeat it; it may not replace it.

## Projects, the first place built on it

One idea per view, and the same row in all of them: a name in bold and one sentence in grey, both 15px.

| View | The one idea | What a row holds |
|---|---|---|
| Timeline (`#c=projects&v=timeline`) | a contribution calendar per project | name; a sentence worked out from its weeks ("Busiest in October; quiet for 3 weeks"); a square a week under one axis of named months |
| List (`&v=list`) | the same rows as a table | name and what the project is; status in words; last active; the last 12 weeks; how many open items are in Today |
| Board (`&v=board`, the default) | which state each is in | a card: name, what it is, the last 12 weeks, the last date |
| Record (`#r=projects/...`) | what is known | what it is, where it stands, 26 weeks of activity, what was decided, who is involved, sessions by date, then one line that counts open items and leads to Today |

**What a square counts** (`connectonion/rem/project_activity.py`, said in words on the page): each message
the owner typed to an agent in the project's folders; a recorded session, once, on a day none of its
messages were kept; a mail the page cites, when the notebook holds its date; the day the page gives as last
activity, when nothing else was counted that day. Decisions and commits are not counted: the notebook holds
no date for either yet. A week starts on Monday in the notebook's zone.

**One scale.** The four steps above "nothing" are the quartiles of every project's active weeks taken
together, so a count is the same shade on every row and rows compare. A week before a project's first dated
activity is not drawn, so a row begins where the project does; this week is ringed; weeks to come are outlines.

**Order.** People's rule (newest contact first), for projects: the week it was last active, newest first;
within a week, the busier of the last twelve first; then by name. Projects with no dated activity for more
than 30 days sit below a worded divider. The page says the rule in one line.

**Time has no end stop.** The timeline opens on this week with a year behind it and grows by half a year at
whichever edge is reached. "Today" returns; ← and → move a month; Home returns too.

**Records are not tasks.** A card quotes no request and names no owner; a record has no step rows and no
"mark done". Open work is counted and linked to Today. The note that a translation is not ready closes a
project's record instead of opening it.

**A phone** shows the name and its sentence above the squares, which scroll under them: 14px squares, about
twenty weeks, the same scale.

## Organisations (#3090)

One idea per view: the list answers "who have I been in touch with, and when"; the record says what is known.

| View | The one idea | What a row holds |
|---|---|---|
| List (`#c=orgs`) | organisations by last contact | name in bold; one sentence; its units as links inside the row; twelve months of contact; "N people · last <date>" in words |
| Record (`#r=orgs/...`) | what is known, in reading order | one sentence of state; known facts as a definition list; the same twelve months; people as rows under unit headings; history with hanging dates |

**No table.** An organisation has few comparable numbers and many missing facts, so columns were mostly
dashes. The list is one column at every width: nothing to pick, sort, collapse or switch.

**Three worded bands** by last contact (the last 30 days, the rest of the last twelve months, longer ago or never), the newest
contact first inside each, then more people. An empty band is not drawn; an organisation with only a name
joins one closing run of linked names instead of taking an empty row.

**One scale** for the contact strip, as for Projects: `--heat-0` to `--heat-4`, the four steps above nothing
being the quartiles of every organisation's active months together. Each square says its month and count in
words. No dated messages, no strip.

**Missing facts take no room.** No dash, no "unknown", no monogram standing in for a logo, no inferred kind.
A sentence, a fact row, a strip or a people group is drawn only when the notebook holds it.

**People are rows, not a tree.** Units are headings that say where they sit and open the unit; each person is
one link row (name, role, last contact). Depth is said in the heading's words, never by indentation.

## Principles, Decisions, Opportunities, Works (#3095)

Every place the rail shows has a page of its own. None falls through to the generic list row. The rules are in
`styles/principles_and_decisions.css` under the `.place-` prefix and hold no caption and no written-out leading.

**Principles are cards.** A principle is short enough to read whole, so the card is the page: the sentence at
`--s-head` bold, the reason at `--s-body`, then "From N decisions" (`--s-ui` bold grey) over the decisions it
was drawn from, each a link to that decision, and "Reach for it when…" under a hairline. Two columns, one below
1100px. The card is `--raised` with `--e1`, lifts to `--e2` on hover with `--spring`, and the whole card opens
the principle while the decision links stay their own targets. The principle most decisions stand behind is first.

**Decisions sit under their project and open in place.** A group head (`--s-lead` bold, the project's name as
a link, "N decisions" beside it) and under it rows; decisions that name no project come last under "No project",
and a notebook with no project links at all shows one plain list. A row is a native `<details>`: Enter, Space
or a click opens it where it is. Closed it shows the title, one grey sentence and "Decided Sep 2". Open it shows
Chosen, Why, What it cost, Principle (the principles drawn from it) and Source, then "Open the full page →".
The source reads "Your words · Sep 7 · the session's page"; a source ID never reaches the screen.

**A decided date is only what the page states.** It is read from the decision's own lead ("Chosen 2026-09-02",
"Decided…", "Settled…", "Agreed…"). A page that states none shows none. The day the file was written or
extracted is never shown as the day you decided.

**Opportunities and Works share one row.** Name in `--s-body` bold, one grey sentence, and on the right the
page's own stated day in words ("3 days ago", "Sep 19"), newest first; a page that states no day shows none.
Row hover is `--fill-hover`, press `--fill-press`. On a phone the sentence wraps to two lines and the date drops
under it; rows are at least 56px tall.

**An empty place says what it will hold.** One component, `placeEmpty(place)`, for every place: the place's
picture, one sentence ("Principles will hold the reasons that keep coming back, each drawn from at least three
decisions."), and the command that fills it as text you can select: `co rem abstract` for Knowledge, Decisions
and Principles; `co rem investigate` for People, Organisations and Projects; `co rem sync` for Opportunities,
Works and Devices; `co rem map-skills` for Skills. "No pages yet" and "Explore memory →" are gone from places.
It is what Principles, Decisions, Opportunities, Works, Devices and the People table show when empty;
Organisations, Projects and Knowledge draw their own pages; `placeEmpty()` already holds their sentence and
command for those pages to call.
`.place-empty-run[data-command]` is the slot for a run button (#3086); it is empty and hidden until that lands.

**Agent sessions** keep their list (#3091 only moved it last); its kicker, tabs, result line, day heads, excerpt
and meta were lifted from 11px to `--s-ui` with `--lh-ui`.

## Density and speed budgets (#2995)

A place may be correct and still be too much. Three things are counted on every place of the rail and on one
record of each kind (a person, an organisation, a project, a knowledge entry; the longest page of its kind), at
1440×900 and at 390×844, by `scripts/measure_rem_reader_places.py`:

- **Blocks on the first screen.** A block is one thing the eye has to take in before it scrolls. It is counted
  inside `#main` with the page at its top; the rail and the top bar are the same on every place and are not
  counted. The rules, in order:
  1. only an element that is drawn and at least 8px inside the first screen counts; words set inside a line (a
     link, a citation mark, a date) belong to their paragraph;
  2. like siblings under one parent (two or more of the same tag and first class: the rows of a list, the
     cards of a column, the columns of a board) are one block, however many there are;
  3. any other element is one block, unless it covers 15 % or more of the first screen's content area and holds
     a drawn child. Then it is a container, and its children are counted instead, by the same rules.
- **Controls on the first screen**: links, buttons and fields that can be reached there.
- **Speed**: `rendered` is the time from choosing a place in an open reader to the first frame that shows it;
  `interactive` runs until the place's content has stopped gaining or losing elements for 300 ms and the page
  answers a task again. A drawing that only moves, such as the graph settling, does not hold the clock. `elements`
  is every element in the document with the place drawn.

| Budget | Limit |
|---|---|
| Blocks on the first screen of a place | 8 |
| Blocks on the first screen of a record | 9 |
| Controls on a first screen | 80 |
| Choosing a place, until it is interactive | under 1 s |
| Elements in the document | under 5 000 |
| Sideways scroll | none |

`tests/e2e/cli/test_rem_density_budget_browser.py` holds every place to these on both invented notebooks. Block
counts are exact; the clock has a wide margin because a place is there in under 100 ms. A place that was over
when the budget was set has its measured count in the test's `OVER`, which may only go down, like the two
columns of "What is left, by place" below.

Measured before and after the first cuts. The fixture columns are the larger of the two invented notebooks; the
`real` columns are one working notebook, measured on its owner's machine, numbers only.
`a → b` is before → after; one number means no change. The fixture columns were measured again after
#3090 and #3095; the `real` columns were not, and still describe the notebook before those two changes. Choosing a place took at most 83 ms on the fixtures and
95 ms on the real notebook; opening the real notebook's file takes about one second to the first content.

| Place | budget | blocks 1440 | blocks 390 | controls | elements | real: blocks 1440 / 390 | real: controls | real: elements | real: interactive ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Today | 8 | 13 | 12 | 38 | 664 | 12 / 12 | 38 | 649 | 35 |
| Waiting | 8 | 6 | 6 | 18 | 331 | 6 / 7 | 46 | 895 | 24 |
| People | 8 | 4 | 3 | 30 | 2105 | 4 / 3 | 47 | 3244 | 39 |
| Organisations | 8 | 11 → 4 | 10 → 6 | 25 → 9 | 552 → 433 | 5 / 5 | 45 | 1706 | 29 |
| Projects timeline | 8 | 8 | 8 | 13 | 3195 | 7 / 7 | 33 | 4077 | 95 |
| Projects list | 8 | 4 | 5 | 11 | 998 → 966 | 4 / 5 | 34 | 1268 → 1248 | 25 |
| Projects board | 8 | 2 | 2 | 13 | 386 | 3 / 4 | 39 | 677 | 22 |
| Keys | 8 | 4 | 4 | 1 | 239 | 6 / 5 | 18 | 2880 | 20 |
| Knowledge graph | 8 | 4 | 4 | 23 | 366 | 4 / 3 | 26 | 503 | 34 |
| Knowledge entries | 8 | 2 | 3 | 27 | 357 | 2 / 2 | 64 | 681 | 15 |
| Decisions | 8 | 3 → 4 | 3 → 4 | 6 → 26 | 272 → 417 | 3 / 3 | 27 | 974 | 21 |
| Principles | 8 | 3 → 4 | 3 → 4 | 1 | 242 → 250 | 3 / 3 | 7 | 281 | 28 |
| Skills | 8 | 4 | 5 | 16 | 319 | 5 / 4 | 72 | 2376 | 29 |
| Sessions | 8 | 2 | 2 | 0 | 240 | 11 / 10 | 11 | 290 | 25 |
| Changes | 8 | 7 | 8 | 6 | 298 | 5 / 6 | 3 | 254 | 29 |
| Person record | 9 | 12 | 10 | 32 | 896 | 8 / 9 | 54 | 3041 | 94 |
| Organisation record | 9 | 9 → 7 | 8 → 9 | 19 | 835 → 811 | 10 / 10 | 34 | 2849 | 76 |
| Project record | 9 | 7 | 8 | 45 | 896 | 5 / 10 | 29 | 1745 | 51 |
| Entry record | 9 | 4 | 6 | 71 → 67 | 925 → 910 | 8 / 6 | 118 → 52 | 1865 → 1535 | 30 |

What was cut: an entry's side drawing draws at most its 24 most connected neighbours and counts the rest in
words (one real entry had 91 marks, each a link, on its first screen: 118 controls became 52); an entry of fewer
than five headings has no outline beside it and no jump bar on a phone; a project's row prints no dash where it
has nothing to say; Organisations is one column of rows in place of its table (#3090: 11 and 10 blocks became
4 and 6). Still over: Today on both sizes and the person record on the invented notebooks; on the real notebook also Sessions (11 and 10 against 8), the organisation record (10 and 10
against 9) and the project record on a phone (10 against 9: the name, the state, Investigate, the sources link,
the tags and the jump bar all stand above its first sentence).

## What is left, by place

Counted by `inventory()` in the test: `caption` is a declaration at 11px, `leading` a line-height written out
instead of a `--lh-*` step. Families off the two stacks and sizes off the scale are at zero everywhere.
Before #3096 Projects stood at 49 and 25; the whole reader at 468 and 372, now 421 and 347. The Agenda calendar's `.cal-` rules count as Agenda.

| Place | caption | leading |
|---|---|---|
| Projects | 0 | 0 |
| People | 18 | 10 |
| Organisations | 0 | 0 |
| Knowledge | 23 | 20 |
| Agenda | 10 | 8 |
| Sessions | 31 | 35 |
| Principles, Decisions, Opportunities, Works | 0 | 0 |
| Today | 25 | 43 |
| Record pages | 42 | 34 |
| Shell and shared | 203 | 151 |
