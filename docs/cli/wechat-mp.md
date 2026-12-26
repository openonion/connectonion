# co wechat-mp

Save an article as a draft in your WeChat Official Account (微信公众号). A person reads the draft and publishes it.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co wechat-mp check                                   # does the key work, may this computer ask
co wechat-mp draft ./post.md --cover cover.png       # preview: title, pictures, what changes
co wechat-mp draft ./post.md --cover cover.png --author 小葱 --yes
co wechat-mp drafts                                  # the drafts in the account
```

`co wechat` is for your personal chats. This is for an Official Account.

## Setup

1. Sign in at [developers.weixin.qq.com](https://developers.weixin.qq.com) and open your Official Account (公众号).
2. Copy its AppID and AppSecret:

   ```bash
   co env set WECHAT_MP_APP_ID <id>
   co env set WECHAT_MP_APP_SECRET <secret> --secret
   ```

3. Run `co wechat-mp check`. WeChat answers only internet addresses on the account's IP allowlist (IP 白名单), and its refusal names the address it saw. Add that address on the same page. A home connection may get a new one from time to time.

## The article

A Markdown file in UTF-8. The first `#` heading becomes the title unless you give `--title`. Front matter between `---` lines is left out. Pictures are files, looked up from the article's folder.

| | WeChat's limit |
|---|---|
| Title | 32 characters |
| Author | 16 characters |
| Summary | 120 characters; empty means the first 54 characters of the text |
| Text | under 20,000 characters, counted with its HTML tags |
| Picture in the text | jpg or png under 1 MB |
| Cover (required) | jpg, png, gif or bmp, up to 10 MB |

`draft` checks all of this before it sends anything.

## What gets lost

WeChat drops some things without telling you. `draft` changes them first and lists every change under `changed`:

| In your file | In the draft |
|---|---|
| Link to another website | its text, with the address in brackets |
| Link to an article on mp.weixin.qq.com | stays a link |
| Link inside the page or to another file | its text |
| Picture on another website | refused by name: save it next to the article |
| `<style>`, scripts, videos, embedded pages | removed |

One outside link survives: `--original https://...` puts it behind Read more (阅读原文) at the end.

Code keeps its letters and loses its colours. Fonts and spacing are WeChat's own; style the draft in its editor if you want more.

## After the draft

Open [mp.weixin.qq.com](https://mp.weixin.qq.com), look at the draft (草稿箱) and publish it there. The API has no field for a label on AI-made content, so set that in the editor too. `co` has no command to publish and none for many articles at once.

Every run makes a new draft. The cover stays in the account's picture library, pictures in the text do not count there. If the answer gets lost on the way, look at `co wechat-mp drafts` before you run it again.

## Which accounts

WeChat's reference lists Official Accounts (公众号) and Service Accounts (服务号) for the draft API. Since July 2025 it has been withdrawing the separate API for publishing from personal and unverified accounts. If yours may not use drafts, `check` and `draft` say so, and nothing is uploaded.

Sources: [save a draft](https://developers.weixin.qq.com/doc/subscription/api/draftbox/draftmanage/api_draft_add.html), [pictures in the text](https://developers.weixin.qq.com/doc/subscription/api/notify/message/api_uploadimage.html), [cover](https://developers.weixin.qq.com/doc/subscription/api/material/permanent/api_addmaterial), [token and allowlist](https://developers.weixin.qq.com/doc/subscription/api/base/api_getstableaccesstoken.html), [who may publish](https://developers.weixin.qq.com/doc/subscription/guide/product/publish.html). Issue [#4271](https://github.com/openonion/connectonion/issues/4271).
