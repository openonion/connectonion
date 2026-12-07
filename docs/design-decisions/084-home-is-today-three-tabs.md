# 084: Home is Today; the reader has three tabs

Status: decided (owner, 2026-12-07). Tracked in #3669. Not implemented; it depends on Today reading Tasks
(#3636 PR 2).

## The owner's words

> 我们只需要有三个部分就够了……skills、原则这些不会常常去看的，我们就叫它 memory……memory 里面，把知识图谱
> 之类的放在下面。
>
> today 和 todo 这两个合并到同一个……直接合并了。
>
> 首页可以做一些统计卡片……之前 Today 的内容直接移交到首页里，也就是主要图标所在的位置，相当于我们的
> Dashboard……最后就剩下 3 个 Tab。
>
> 在还没有 Task 或 Bot，只有 Memory 的时候，就只显示 Memory……左侧边栏有内容的时候才显示内容，没有内容的时候它就
> 没有东西。

## The decision

The rail held up to 16 places in five groups (`railPlaces()` in `reader_ui/scripts/rail_and_settings.js`).
It becomes three:

| Tab | Holds | Replaces |
|---|---|---|
| **Home**, opened by the logo | a stat strip, then every Task (#3636): **Needs you** first, then in progress and waiting on others, then done today (folded). One line at the top says what REM did overnight. | Today, Waiting on you, To do, the pages' Open threads |
| **Bots** | one card per Bot: its device, model, current Task, and whether it is asking. Devices are listed underneath. | Agents, Devices, Sessions |
| **Memory** | search and the knowledge graph on top. Below them: People, Orgs, Projects · Knowledge, Decisions, Principles, Opportunities, Works · Skills · Memory changes | everything else |

Keys move to Settings.

## Rules that keep it honest

1. **One list, not Today plus To do.** Two lists would show the same Task twice. The owner would have to
   learn which list holds what. A single list sorted by "does this need me" does both jobs: the day is
   done when Needs you is empty, and the backlog is one scroll further down.
2. **The stat strip never pushes the first question below the fold.** At 1440×900 and at 390 wide, the first
   ask is visible without scrolling. The strip has 3–4 small cards. Each card is a link to what it counts.
   There are no charts and no vanity totals (such as a count of everyone in the notebook).
3. **Answer in the row.** Choices, a draft's Send, and a push approval are buttons on the row. Details
   slide in from the right; the list stays where it was.
4. **Old links keep working.** `#c=<category>` opens that Memory section. `#view=…` opens the matching Home
   filter.
5. **Undo, not "are you sure".**
6. **A tab shows only when it has something.**
   - Memory always shows.
   - Home shows once the notebook holds any Task, in any status, so clearing every ask shows the empty
     state instead of making the tab vanish.
   - Bots shows once one Bot exists.
   - With Memory alone, the logo opens Memory.
   - Inside Memory, a section with no pages is not listed. This is the existing `railHas` rule, moved one
     level down.

## Alternatives rejected

- **Today and To do as two tabs** (the first proposal that day): the same Task appears in both.
- **A dashboard of stats in place of the list**: the page looks busy but the owner cannot act on it. The
  stats are allowed only as a strip above the list.
- **Keeping People, Orgs and Projects as top-level tabs**: they are reached mostly from a Task's links or
  from search, so they sit first inside Memory.

## Related

#3669 (the work), #3636 (Tasks), #3072 (what Today holds), #3604 (rail), #3131 (design system), DD-085
(push approvals appear in Needs you).
