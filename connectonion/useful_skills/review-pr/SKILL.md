---
name: review-pr
description: Review GitHub pull requests. Use when user says "review PR", "review pull request", or "/review-pr".
---

# PR Review Skill

Review a GitHub pull request for code quality, correctness, and best practices.

## Instructions

1. **Get PR information**:
   - If no PR number is given, list open PRs.
   - With a PR number, read its metadata, checks, discussion, and complete diff.

2. **Analyze the changes**:
   - What does the PR do?
   - Does the code follow project conventions?
   - Are there correctness, error-handling, compatibility, or security bugs?
   - Do tests cover the important failure modes?

3. **Provide an evidence-based review**:
   - Put concrete findings first, ordered by severity.
   - Include file and line references.
   - Distinguish blockers from optional suggestions.
   - Approve only after tests and CI support the conclusion.

## Dev blog review for ConnectOnion contributions

When the repository uses the ConnectOnion blog gate, read each added or
updated post under `docs/blog/` in the current diff. A maintainer's `no-blog`
waiver covers trivial changes. Otherwise flag a missing post.

Run `python scripts/blog_audit.py <post>` first; the blog gate runs the same
script. A ❌ line is AI language that fails the gate; fix it in the post. A ⚠
line is for you to judge. The script only finds wording; the review below is
still yours.

For each post, identify the concrete problem, the observation that changed
the approach, and what the reader learns. Check claims and numbers against
the diff and actual test results. If the post only lists changes, name one
specific revision that would make the story clear.

Report the post path, one supporting observation and a **ready** or **revise**
recommendation in the review. Recheck edited posts. The team decides whether
to accept the writing. Never claim human sign-off on the team's behalf.

## Review Checklist

- [ ] Code correctness
- [ ] Project conventions
- [ ] Error handling
- [ ] Compatibility and performance
- [ ] Test coverage
- [ ] Security considerations
- [ ] Documentation impact

Reading or submitting a GitHub review must use the agent's normal approval and
authentication policy; this skill grants no shell or network permissions.
