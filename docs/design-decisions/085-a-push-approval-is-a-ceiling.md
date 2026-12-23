# 085: A push approval is a ceiling per recipient; widening asks, tightening never does

Status: decided (owner, 2026-12-07). Tracked in #3663. Supersedes the per-topic auto/ask/never approval
shape in DD-082 for proactive pushes.

## The owner's words

> 要先判断他跟我什么关系，比如他跟我是合伙人，那你就根据我们俩合伙人的理解，给他去看他应该知道的事情。
> 这个 AI 应该有 common sense……主动推送可以先发给我批准，然后就主动推送了……如果我拒绝了，才不主动推送；
> 否则都主动推送。
>
> 每天晚上由近到远，逐渐一个一个来问我吧。

## The problem

#3663 said two things that looked contradictory. Policy changes are free, so a new rule takes effect at
once. Pushing waits for the owner's approval. If every new topic needed approval, the owner would be asked
every night, which breaks "ask once, then push". If no new topic needed approval, the one approval would
mean nothing.

## The decision

**An approval sets a ceiling, and rules work freely under it.**

- **Who is asked, in what order.** The night ranks the people it judges should be kept informed, nearest
  first: role (cofounder and partner, then client, then acquaintance), then shared projects, then how
  often and how recently the two talk. Each night it proposes at most **3 new** people, one Task each, and
  never has more than 3 unanswered at once.
- **The approval is per recipient.** It records three things: the recipient, the channel (`via`, default
  the agent inbox), and the **highest level** allowed (`work` or `personal`). `sensitive` never flows
  automatically; that is a red line, enforced in code. The topics shown in the approval Task are examples
  of what will flow, not a whitelist. Answers: 推送 · 改一下 · 不推送.
- **Under the ceiling, nothing asks.** A new topic at or below the approved level takes effect at once and
  flows that night. So do new pages and new paragraphs under approved topics.
- **Above the ceiling is a new authorization.** It goes into that person's one Task, the same way as the
  first approval, and the old ceiling holds until the owner answers. That covers:
  - a recipient never approved;
  - a different channel;
  - a higher level;
  - a change of role or of shared project.
- **Tightening is immediate and never asks.** That covers 不推送, a lower level, a removed topic, and an
  owner correction.
- **The night never widens a rule the owner wrote himself.**
- **Each item is sent once.** A sha256 ledger of what was actually sent decides what is new. A page never
  sent goes whole; a page sent before sends only what changed.

## Alternatives rejected

- **A topic whitelist per recipient** (auto/ask/never per topic, the first implementation in #3671): it
  asks again for every new topic. The owner said to ask once.
- **No approval at all**: the first push to a new person is irreversible, and the owner asked to see it once.
- **A weighted evidence score** (how often the two talk, how many threads, and so on) as the basis of
  policy: the owner called it 虚的. The relationship plus the model's common sense decide what a person
  should know. The evidence only orders who is asked first.

## Consequences

- The migration of existing policy (#3662, #3670) brings rules whose evidence is not an owner decision
  (75 on the owner's notebook copy) across as *proposed*. They go through the approval Task, never as
  grants.
- What a person receives can grow without a question, as the owner's work grows, inside a scope the owner
  approved once.

## Related

#3663 (flow stage), #3671 (night proposals), #3542, DD-082, DD-083, DD-087 (where the ceiling is stored).
