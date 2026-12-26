# co cnblogs

Publish one Markdown file on your own blog at cnblogs (博客园), or save it there as a draft.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co cnblogs post ./post.md                    # shows what it would send, and to whom it is visible
co cnblogs post ./post.md --draft --yes      # saves a draft that only you see
co cnblogs post ./post.md --ai --yes         # publishes it, labelled as written by AI
co cnblogs status 19246558                   # waiting for review, approved or refused
```

## Setup

Create a Personal Access Token at [account.cnblogs.com/settings/tokens](https://account.cnblogs.com/settings/tokens), signed in to your own account.

```bash
co env set CNBLOGS_TOKEN <token> --secret
```

## The file

One `.md` file, saved as UTF-8. The title is `--title`, or `title` in the front matter, or the first `#` heading. Tags are `--tag`, or `tags` in the front matter.

```markdown
---
title: 用 100 行代码做一个终端 agent
tags: [python, agent]
---

正文从这里开始。
```

- The front matter itself is never published. A file with `draft: true` in it is saved as a draft.
- When the first heading says the same as the title, it is left out of the text, because the site shows the title above it.
- The API takes text only. Pictures that are files on your computer are named in the preview and in the result; put them on the web first and link them with `https://`.

## What the preview tells you

- **Visibility.** cnblogs publishes a post unless it is told not to, so `co` always says which of the two it wants.
- **The AI label.** cnblogs shows no label unless it is asked to. Use `--ai` whenever AI wrote the text.

There is no command that takes a post back. Delete it at [i.cnblogs.com/posts](https://i.cnblogs.com/posts).

## After publishing

People at cnblogs review public posts. Until then the address can answer 404. That is no failure: ask `co cnblogs status <id>`, and do not post it again. If the connection breaks while a post is sent, `co` says so. Look at your list of posts before you run the command again, since the post may be there already.

One file per command, on purpose. There is no option for many.

Not included: changing or deleting a post, uploading pictures, HTML files.

Sources: [the site's API page](https://www.cnblogs.com/cmt/articles/19246558). Issue #4266.
