# co article

Get one Markdown article ready for Juejin (掘金), CSDN and Zhihu (知乎). A person pastes it into each site and publishes.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co article check ./post.md --for juejin                # name every limit it breaks
co article prepare ./post.md --for juejin,csdn,zhihu   # one folder for each site, and the steps
co article prepare ./post.md --for zhihu --original https://example.com/post --ai
```

We found no official way for a program to publish on these sites. Tools that do it anyway use your sign-in cookie, which can break at any time and puts the account at risk. `co article` needs no account: it does the work before the last click and leaves the click to you.

## The article

A Markdown file in UTF-8. What the options say can also stand in its front matter, and a site may have a part of its own:

```markdown
---
summary: 我们给 co 加了一条命令……
tags: [Python, 微信]
cover: cover.png
original: https://example.com/post
juejin: {tags: [Python], summary: 写给掘金读者的五十到一百字摘要……}
---
# 标题
```

Put quotes around a value that holds `: `, as YAML asks.

## What you get

`post-ready/` next to the article, with a folder for each site:

| File | |
|---|---|
| `title.txt`, `summary.txt`, `tags.txt` | to copy; Zhihu has no summary and calls tags topics (话题) |
| `article.md` | for Juejin and CSDN, whose editors take Markdown |
| `article.html` | for Zhihu: open it in a browser, select all, copy, paste |
| `picture-1.png`, ... | the article's pictures, numbered |
| `cover.png` | if you gave one |

The steps for the person are in the output, with the address of each editor. A folder that exists is never overwritten.

## What changes in the text

- **Pictures on your computer.** A pasted text cannot carry them. Each becomes a line like `【图 1：架构】`, and you put `picture-1.png` there. Pictures with an `https://` address stay; look at the preview, because some sites cannot fetch some addresses.
- **Links to your own files or to a place in the page.** The text stays, the link goes. Each one is listed under `changed`.
- **The first `#` heading** becomes the title and leaves the text, because the site shows the title itself.
- `--original` adds the address of the first publication as the last line.

Code samples stay as they are.

## Limits it checks

| | Juejin | CSDN | Zhihu |
|---|---|---|---|
| Summary | 50 to 100 characters | up to 256 | none |
| Tags | 1 or 2 | up to 5 | no published number found |
| Title | no published number found | no published number found | no published number found |

These numbers come from people who write about these editors, linked below, because the sites do not publish them where we could find them. Juejin gave 2 or 3 tags by account level in 2021, and one author reports a single tag today. If an editor shows another number, the editor is right, and we would like to hear it.

## If AI wrote or helped

Since September 1, 2025, Chinese rules require people who publish AI-made content to say so and to use the label that the site offers. Add `--ai`. The text then ends with `本文由人工智能辅助创作。`, and the steps name the site's own label where we know it: 创作声明 on Zhihu and CSDN.

## Before you send it everywhere

Give a site only what fits its readers, and change the title and the opening for each. The same text on many sites is what these platforms act against. Each site has rules of its own: [Juejin](https://juejin.cn/post/6844903448794808328), [Zhihu on AI content](https://zhuanlan.zhihu.com/p/1945129544358028875).

CSDN offers a [browser extension](https://sync.csdn.net/) that saves drafts on many sites with the sign-ins in your browser. The other sites have not said that they approve it. `co` does not use it.

Sources: [Juejin's limits](https://www.publishport.app/zh/blog/juejin-auto-publish/), [CSDN's limits](https://www.publishport.app/zh/blog/csdn-auto-publish/), [Zhihu's AI label](https://www.publishport.app/zh/blog/zhihu-auto-publish), [editors compared](https://juejin.cn/post/7719719911372718107), [Juejin on tags, 2021](https://juejin.cn/post/6981103809099464711), [labelling rules](https://www.cac.gov.cn/2025-03/14/c_1743654684782215.htm). Issue [#4269](https://github.com/openonion/connectonion/issues/4269).
