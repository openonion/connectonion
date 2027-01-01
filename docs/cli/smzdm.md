# co smzdm

Is this a good price in China? Compare products, deals, reviews and rankings from SMZDM (什么值得买).

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co smzdm search "降噪耳机" --max 1000      # products in several shops, today's price beside the usual and lowest
co smzdm deals "降噪耳机" --max 1000       # good prices that people checked, with the steps to get them
co smzdm reviews "索尼 WH-1000XM5"         # likes and dislikes, with quotes and the articles behind them
co smzdm top "防晒霜 油皮"                 # what ranks high, and in which ranking
```

All four only read. A person buys in the shop behind the link.

## Setup

1. Sign in at [ai.zhidemai.com/haina-platform](https://ai.zhidemai.com/haina-platform) with a mainland China phone number. That is Haina (海纳), the platform SMZDM opened for agents.
2. Apply for a key. SMZDM reviews the request.
3. Under API Key 管理, switch on 商品检索 Pro, 好价检索 Pro, 商品评论信息 and 热榜检索 for the key. The API switch counts here, and the MCP switch is separate.
4. Save it: `co env set HAINA_API_KEY <key> --secret`

**Cost:** each command is one call. An account has a number of free calls each month. After that SMZDM takes the price of each call from the account's balance, and its agreement says the balance can go below zero. The prices are on its 价格与计费规则 page.

## What each prints

- `search`: `price_yuan` today, and `compare_yuan` with SMZDM's own names: 常卖价 (the usual price), 历史最低 (the lowest ever), 30天最低 (the lowest in 30 days). `sold` and `comments` are the shop's own counts.
- `deals`: `price_yuan`, the `price` as written, `coupon`, `offer`, the `steps`, and when it was `posted`. Deals end without notice.
- `reviews`: up to five products that match, each with its `points` by kind: 优点 (likes), 缺点 (dislikes) and others. `-n` counts for each kind, so dislikes are never cut off by likes. Give an exact product name. A kind of product finds nothing.
- `top`: products with their `best_rank` and `rankings`. When no ranking matches the words, a `note` says so.
- `--max` drops what costs more, and what has no price in numbers. `above_the_price_or_without_one` counts them. `not_shown` counts what `-n` left out.

## Limits

- SMZDM's agreement asks you to show its name with its information, to keep the key to yourself, and not to pass the interface on to others or use it for data analysis. Each answer carries `source`.
- Searching articles (内容检索 Pro) is left out: SMZDM shuts it down at the end of December 31, 2026.

Sources: [the platform and each interface](https://ai.zhidemai.com/haina-platform), [its developer agreement](https://ai.zhidemai.com/legal/developer). Issue [#4278](https://github.com/openonion/connectonion/issues/4278).
