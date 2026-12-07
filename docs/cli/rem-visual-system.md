# The REM reader's visual system

The live and offline reader open in Porcelain (冷瓷青翠) by default. Settings offers four skins.
A component describes its role once in HTML. The selected skin supplies its appearance; the light and dark
themes supply values for the same colour roles.

The reader assembles its HTML from `connectonion/rem/reader_ui/`. The shared custom properties live in
[`styles/tokens.css`](../../connectonion/rem/reader_ui/styles/tokens.css), checked by
`tests/unit/test_rem_reader_style_sheet.py`. This page describes how pages and components use them.

## Inspect a skin in the reader

In **Settings → Appearance → Skin**, open the link named for your selected skin, such as **Klein design guide**. The guide also has a direct address, `#view=skin-guide`,
in both the live reader and its offline HTML. It shows the active skin at the current theme and screen
size. To compare skins, use **Back to Settings**, select another skin and close the sheet. Each swatch previews the skin in the selected theme, and the current choice is labeled **Selected**.

The guide pairs rendered components with the CSS values behind them. Its Markdown export gives a designer
or coding agent the current skin's tokens, their roles and the relevant reader source files. Include the
changes you want when handing it to an AI. You can open the guide on an empty notebook.

## Choosing a skin

| Settings name | How to recognise it |
| --- | --- |
| Porcelain · 冷瓷青翠 | Near-white paper, cool slate text and a viridian accent on navigation and activity. |
| Klein · 克莱因蓝 | Cool blue-grey canvas, ultramarine navigation and a deep blue night panel. The accent lightens for dark surfaces. |
| Onion · 洋葱书系 | Ruby accents, charcoal night panels and compact, nearly square corners. In dark mode, warning text uses warm coral. |
| Classic · 经典黑白 | Ink-on-paper navigation, neutral surfaces and broad rounded cards. Alerts retain their own colour. |

Compare Today on the same synthetic notebook in [all four light skins](rem-visual-atlas/four-skins-light.jpg) and [all four dark skins](rem-visual-atlas/four-skins-dark.jpg).

Theme (System, Light or Dark) controls the brightness of the selected skin. Inspect the active combination in the design guide. The Skin command in search opens Settings at the current choice.

## Shared components

All four skins use the same interaction states, page frames and responsive control sizes. The skin supplies colours, radii and surface treatments.
Pages choose a layout according to their job.
Today is a task surface. People, Organisations and Knowledge are for finding and reading records.

In a source checkout, [open the component screenshot atlas](rem-visual-atlas/overview.html) to review the design references at 390, 768 and 1440 px in light and dark. The rc42 reference section shows the released reader with synthetic records.

### Page layout and navigation

| Layout | Desktop | Narrow screen | Examples |
| --- | --- | --- | --- |
| Reading | `--measure` (720 px) content column, prose capped at `--measure-read` (34 em) | One column, 16 px gutters | Knowledge, project or person record, password detail |
| Directory | Anchor the title to the leading edge of the shared 1120px frame. Narrow results occupy its first 720px. Tables and multi-column work can use the full frame. Loading, empty and populated states keep the same anchor. | One-column rows. Preserve the name, useful metadata, and row action | Password list, People, Organisations |
| Workspace | Up to 1120 px for the primary surface and supporting column combined | Primary activity first, supporting information below or in a drawer | Today, project board |

The desktop rail and phone bottom navigation belong to one shell, with shared names, icons, order, and selection state.
Desktop uses a left rail. Phone uses the bottom bar and More. Preserve the page title and a labeled route back from
detail views. A record opened from a list returns to its filter, expanded results and scroll position. A record opened by a direct link points back to its own directory. Tabs change the current view
and use the existing ink underline. The rail’s active item uses the current skin’s accent and an active label.
Align reading titles with the leading edge of the record's main column. An avatar
can sit with the title in a person header. The section index and local graph
belong beside the main column or below it on a phone.

### Component rules

| Component | Shared rule |
| --- | --- |
| Primary button | One filled ink button per active page or dialog for its main action. Use a verb that names the outcome. The existing `--green` and `--on-green` tokens carry this role. |
| Secondary and quiet buttons | Outline for a secondary action. Plain text or icon for a quiet action. All variants share spacing, focus, hover, pressed, disabled and working states. Icons alone need an accessible name. Aim for 40 px desktop and at least 44 px touch targets. |
| Close, Back, Cancel | Close uses the shared X icon button at the top trailing edge of an overlay, with an accessible name, Escape support, and focus returned to its opener. Back is a labeled navigation action. Cancel names a real cancellation and reports the outcome if work is in flight. |
| Tags, filters, status | A tag is neutral metadata. A filter uses the shared selected keycap and an accessible pressed or selected state. A status uses a word and may add an icon or colour. A tag that opens a page uses link semantics. |
| Page, card, inset | `--canvas` for the page, `--paper` for sheets, `--well` for insets, and `--rule` for dividers. Use existing elevation levels for sheets, panels, and dialogs. Use the skin’s control and card radius tokens. |
| Emphasis and feedback | Use the 1 px hairline for separation. Mark the current place with an edge and active label, and show focus with its own outline. Use the active skin’s accent for navigation and activity. Pair the warning colour with text. Delegated authority uses the selected answer's wording and a separate rim. |
| Fields and feedback | Place visible labels above inputs and validation beside the relevant field. The action owns its working, success and failure messages. A retry is offered when the action can safely be repeated. |

### Using the components in a new page

The implementation lives in [page frames](../../connectonion/rem/reader_ui/styles/page_frames.css),
[action controls](../../connectonion/rem/reader_ui/styles/action_controls.css),
[surfaces and navigation](../../connectonion/rem/reader_ui/styles/reader_surfaces.css) and the
[dismiss button](../../connectonion/rem/reader_ui/scripts/dismiss_control.js).

The shared primitives are ordinary HTML attributes and classes. A renderer can use them with `el()`;
the same markup works in the standalone HTML snapshot. Keep the action handler, accessible label and
record data in the renderer that owns them. For instance, a choice that filters the records can be built as

```js
const filter = el("button", {
  type: "button", class: "control-choice", "aria-pressed": String(selected), text: t("Recent")
});
filter.onclick = selectRecent;
```

| Reusable part | How a renderer uses it |
| --- | --- |
| Page frame | The router assigns `data-layout="reading"`, `directory` or `workspace` to the main landmark. `page_frames.css` sets its content measure and gutters. A wide record can keep its section index beside its reading column. Mark narrative text with `.reader-prose` for the 34 em line length. |
| Action | A native button or action link carries `data-action="primary"`, `"secondary"` or `"quiet"`. Use native disabled state and `aria-busy` when relevant. All four skins size standalone targets with `--control-size`. |
| Selection and form | `.control-choice` uses the control's selected state, `.control-tab` identifies a view switch, and `.control-field` styles a labeled native input. |
| Sheet, row and metadata | Apply `.reader-sheet` to a grouped surface, `.reader-inset` to a recessed detail, `.reader-row` to a list or table row and `.reader-empty` to an empty state. A `.reader-tag` on a span is metadata. Use an anchor with an actual destination for a navigable tag. A `.reader-status` carries the status in its text. |
| Dismiss | Create a button with `dismissControl()` and connect it to the surface's existing close path. That path handles unsaved work, focus return and Escape. Use a separately labeled action to cancel a job. |
| Skin | `tokens.css` owns shared measurements, colours and theme values. Skin changes in Settings are applied to the existing document. New components use these variables for their rendering. |

Verify a new use in light and dark at 390, 768 and 1440 px, and check a skin switch in Settings.
Exercise the keyboard and the return path with the actual component on its page.

## The rules a page is judged by

1. One hierarchy per screen. One thing is largest; everything else is body or smaller.
2. Type carries structure. A level is a step of the scale or a change of weight, never a new family, a box
   or a tint.
3. Colour carries meaning. Ink and its greys are the page. Green and red each mean one thing (below) and are
   never decoration.
4. Use at least 13px for labels, states, dates and navigation. Use at least 15px
   for sentences and table cells. Reserve 11px for axis ticks and icon-attached counts.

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
| `--s-meta` | 11px | axis ticks and icon-attached counts | `--lh-ui` |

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

The values in this table are the default Porcelain light palette. The design guide shows the selected skin and theme’s resolved values.

| Token | Light | Meaning |
|---|---|---|
| `--canvas` | #fdfdfe | the page: white on white (#3589), a breath of blue so it is never warm (`B >= G >= R`) |
| `--rail-bg` | #fafbfd | the rail: a hair off the page, told apart by its hairline |
| `--paper` | #ffffff | crisp Cold Porcelain page canvas |
| `--ink` | #0d1315 | pure Obsidian ink, and the darkest step of any measure |
| `--grey` | #4f5e66 | second cool slate ink: what explains a row (a sentence under a name, a date, a column head) |
| `--pencil` | #8b99a1 | REM's inference: dashed lines and outlines. Never a text colour |
| `--rule` | #dae3ec | crisp Cold Porcelain hairlines between rows |
| `--well` | #f3f6f9 | porcelain inset: an empty cell, an input, a hovered row, a segment track. Light enough that it never reads as a grey-blue chip on the white page (#3608) |
| `--green` | #0d1315 | **the one primary action** of a screen (Obsidian keycap on light, porcelain on dark) |
| `--red` | #d41e63 | crisp Onion Rose-Pink for overdue items (replaces alarm red) |
| `--night` / `--night-2` | #0d1315 / #151e22 | pure unmuddied Obsidian instrument surfaces (`.night-card`, execution dock, batch bar — zero purple mud) |
| `--viridian` / `--viridian-bright` | #007a45 / #00ff85 | Lucid Viridian structural signal, active edge, and REM sleep hypnogram curve |
| `--rose-bright` | #ff5492 | `<= 1%` Rose-Pink quiet lever & dawn awakening node on Obsidian |

Pluggable skins (`#3470`) override these semantic tokens under `:root[data-skin="klein" | "onion" | "classic"]` inside `/* fuse:tokens */`, selected in **Settings → Skin** (`co-rem-skin`).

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

Weekly activity uses five steps on one scale. `--heat-0` is the empty well. The next three steps (`--heat-1`, `--heat-2`, `--heat-3`) mix Viridian with paper at 18%, 42% and 70%. `--heat-4` is solid Viridian. The strip names what was counted and the period each cell represents.

Dark is the same names under the two theme selectors; a page never writes a dark value of its own.
Check the dark page and its night card together. The night surface and its edge
carry the instrument's shape, while the curve carries activity. On dark
Porcelain the night card uses `#10191d` against the `#080c0e` canvas,
with a visible edge and a separate panel surface.

### Privacy and reply states

The display control names its current privacy scope on desktop and phone.
**Hide labelled passages** preserves the notebook's sections. **Public only**
also closes private sections on owner views. A prepared shared view preserves
the sections chosen for it. The scope belongs in the text as well as the menu
selection, so it stays readable in all four skins.

At 320 and 390px, open the full-screen writer, try Send before answering, answer
from Reply assistance and simulate a conflict. Standalone options and
expandable controls have 44px touch targets. Check the week calendar with and
without weather at 768px and 1440px, the mobile sessions filters, and the same
directory with and without records. [Release evidence](../releases/1.9.7rc45.md).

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

**Porcelain shows one principle per row** across the directory at every viewport width. Read down the titles and
two-line reasons. Open a title to read the full principle. The evidence control shows how many decisions support
the principle and when they were seen. Open it with a tap, Enter or Space for the decision links and usage note.
A directly stated principle shows its source date as text. The other skins keep their complete cards.
The directory, record and backlinks use the same evidence, including translated headings and older relative links.
Principles with the most supporting decisions come first.

**Decisions sit under their project and open in place.** A group head (`--s-lead` bold, the project's name as
a link, "N decisions" beside it) and under it rows; decisions that name no project come last under "No project",
and a notebook with no project links at all shows one plain list. A row is a native `<details>`: Enter, Space
or a click opens it where it is. Closed it shows the title, one grey sentence and "Decided Sep 2". The preview line gives way to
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
