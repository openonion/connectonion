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
| `--canvas` | #fdfdfe | the page: white on white (#3589), a breath of blue so it is never warm (`B >= G >= R`) |
| `--rail-bg` | #fafbfd | the rail: a hair off the page, told apart by its hairline |
| `--paper` | #ffffff | crisp Cold Porcelain page canvas |
| `--ink` | #0d1315 | pure Obsidian ink, and the darkest step of any measure |
| `--grey` | #4f5e66 | second cool slate ink: what explains a row (a sentence under a name, a date, a column head) |
| `--pencil` | #8b99a1 | REM's inference: dashed lines and outlines. Never a text colour |
| `--rule` | #e2e8ee | crisp Cold Porcelain hairlines between rows |
| `--well` | #f3f6f9 | porcelain inset: an empty cell, an input, a hovered row, a segment track. Light enough that it never reads as a grey-blue chip on the white page (#3608) |
| `--green` | #0d1315 | **the one primary action** of a screen (Obsidian keycap on light, porcelain on dark) |
| `--red` | #d41e63 | crisp Onion Rose-Pink for overdue items (replaces alarm red) |
| `--night` / `--night-2` | #0d1315 / #151e22 | pure unmuddied Obsidian instrument surfaces (`.night-card`, execution dock, batch bar — zero purple mud) |
| `--viridian` / `--viridian-bright` | #007a45 / #00ff85 | Lucid Viridian structural signal, active edge, and REM sleep hypnogram curve |
| `--rose-bright` | #ff5492 | `<= 1%` Rose-Pink quiet lever & dawn awakening node on Obsidian |

Pluggable skins (`#3470`) override these semantic tokens under `:root[data-skin="klein" | "onion" | "classic"]` inside `/* fuse:tokens */`, switchable in **Settings ▸ Skin** (`co-rem-skin`) or `⌘K`.

The **3D knowledge graph** is the one place hue names a kind (#3309): there every mark is a sphere, so colour does
the work shape does on the 2D map. Tag pages take the accent (`--green`, ink in light mode); the other kinds are
four desaturated colours at one lightness (OKLCH L .60 in light, .74 in dark): `--kind-people`, `--kind-orgs`,
`--kind-projects` and `--kind-notes` (sessions share the notes' grey). They are never a call to action, a one-line
legend in the map's header and a dot before each row of its side list name them, and they are read only by the
3D graph (`GRAPH_3D_TONE` and the `.gx-dot` rules); nothing else on any page may use them.

The graph is 3D wherever 3D can run, and there is no switch between two maps (#3603). It can run on a computer
reading the live reader with WebGL, because the Host serves the engine. The flat map is only what is drawn where
3D cannot run: a phone, a snapshot (no Host to serve the engine), the reader over the relay (it never carries the
1.4 MB engine), a browser without WebGL, an engine that failed to load, and reduced motion. The page says nothing
about dimensions there.

How much of something there was is said in **steps of ink, never in hue**: `--heat-0` (nothing, the well),
`--heat-1`, `--heat-2`, `--heat-3`, `--heat-4` (all of the ink). They are mixed from ink and paper, so the dark
theme follows without a second set. A strip that uses them always says in words what is counted and what a
step means.

Dark is the same names under the two theme selectors; a page never writes a dark value of its own.

### White on white, told apart by depth (#3589)

The page is white, and so is every sheet on it. A list or a card is told from the page by `--e1`: a hairline
ring, a contact shadow and one soft layer under it. `--e2` is a raised panel, `--e3` a menu or a dialog. A page
never tints its background to make a card visible, and a component never writes a shadow of its own.

A table is a sheet too (`.sheet-scroll` carries `--e1`), and a hovered row in it is the inset (`--well`), never
the colour of a hairline.

### One chosen state (#3608)

The option that is on in a set of options (a filter, a segment, a row of chips) is **the keycap**: `--green`
under `--on-green`, bold, with no shadow. It is Obsidian by day and porcelain at night, because it is the same
ink as the primary action. Nothing else marks a choice: no grey fill, no ink ring, no raised white chip.
Three things are not a set of options and keep their own mark: a view switch that changes the whole page (an
ink underline), a row in a menu (a tick and bold), and a switch (viridian when on). The policy's "by itself"
adds a green rim (`--e-signal`) to its keycap, since it is the one answer that lets something leave without the
owner. `tests/unit/test_rem_one_look.py` lists every set and fails when one paints its own.

### States and overlays (#3359 T1)

A state is **ink or paper at an alpha**, written once in the sheet; no rule mixes its own colour (a test fails on
any `color-mix()` outside the sheet). Dark follows because `--ink` and `--paper` flip.

| Token | Value | Use |
|---|---|---|
| `--fill-hover` | ink 4 % | a control under the pointer |
| `--fill-press` | ink 7 % | a control being pressed |
| `--fill-chip` | well 50 % on paper | a tag chip, quieter than an inset |
| `--tint-red` | red 8 % | behind a slot REM needs the owner to answer |
| `--frost` / `--frost-grain` / `--frost-blur` | ink 5 %, an ink grain every 4 px, 0.24 em | the frosted cover over a sensitive passage (#3604): neutral glass, never a colour |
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
- Hover adds to a row and takes nothing away (#3589): a tint, and actions that appear in a place the row
  already keeps for them. No control is swapped for another under the pointer and the row keeps its height.
- In a grouped list the group's name is the heaviest type; its rows are sentences in regular weight.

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

## What is left, by place

Counted by `inventory()` in the test: `caption` is a declaration at 11px, `leading` a line-height written out
instead of a `--lh-*` step. Families off the two stacks and sizes off the scale are at zero everywhere.
Before #3096 Projects stood at 49 and 25; the whole reader at 468 and 372, now 421 and 347. The Agenda calendar's `.cal-` rules count as Agenda.

| Place | caption | leading |
|---|---|---|
| Projects | 0 | 0 |
| People | 18 | 10 |
| Organisations | 58 | 37 |
| Knowledge | 28 | 25 |
| Agenda | 10 | 8 |
| Sessions | 31 | 35 |
| Principles, Decisions, Opportunities, Works | 0 | 0 |
| Today | 25 | 43 |
| Record pages | 42 | 34 |
| Shell and shared | 203 | 151 |
