# co weibo

Search Weibo (微博), read the comments you got, and post, through Weibo's own command line.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co weibo whoami
co weibo search "AI agent"
co weibo comments                                    # comments on your own posts
co weibo post "今天发布了新版本" --image a.png         # preview: text, account, price
co weibo post "今天发布了新版本" --image a.png --yes   # everyone can see it
```

Weibo offers more calls than these. Its list depends on your plan, so ask for it:

```bash
co weibo calls --group article                       # what there is, and what your plan allows
co weibo show <group> <action>                       # the inputs and the price
co weibo run <group> <action> '{"name": "value"}'    # a long article: --input-file article.json
```

## Setup

```bash
npm install -g @weibo-ai/weibo-cli   # Node 18+
weibo-cli auth login                 # your own account; --device on a server
```

Type the package name in full. The packages called only `weibo-cli` on npm and PyPI come from other people. `co weibo` checks which one it found and starts only Weibo's.

Weibo's command line keeps the sign-in, in the system's keychain where there is one. `co` does not see it.

## What it costs

Weibo sells its calls in packs, and reads count too. [Weibo's plan page](https://open.weibo.com/cli/plan) has the prices. Weibo may also ask for an identity check first; `weibo-cli doctor` says what your account still needs.

## What runs at once and what waits

| Call | What happens |
|---|---|
| `whoami`, `search`, `comments`, `calls`, `show` | runs at once |
| `run` with a call that Weibo's guide uses for looking things up, such as `statuses user_timeline/biz` | runs at once |
| `post`, and `run` with any other call | prints a preview until you add `--yes` |

The preview shows the exact text, the account and what Weibo says about the call. That is for the agent to judge: go on, or ask its user first. A post is public at once, and `co` has no command that takes it back. The account's owner can delete it on Weibo.

`post` looks in Weibo's list for the one call that takes a text, or a text and a picture. If there are several, it names them and posts nothing; choose one with `--call`.

## When the answer gets lost

If the connection breaks after a post was sent, it may be out. The error says so. Look at your own posts before you post again:

```bash
co weibo run statuses user_timeline/biz
```

## Limits

One picture for each post. Weibo's command line cannot take a text that starts with `--` and also holds a `=`, so `co` refuses that one.

Sources: [package](https://www.npmjs.com/package/@weibo-ai/weibo-cli), [plans](https://open.weibo.com/cli/plan), [launch report](https://finance.sina.com.cn/tech/digi/2026-06-26/doc-inietsps5205508.shtml). Issue [#4273](https://github.com/openonion/connectonion/issues/4273).
