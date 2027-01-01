# co mcdonalds

McDonald's in mainland China: find a store, read its menu, use your coupons, see the price, and place an order to collect yourself.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co mcdonalds stores --city 北京市 --near 望京              # each with its store_id
co mcdonalds menu 1450123/145012301 --find 巨无霸          # codes and prices
co mcdonalds coupons 1450123/145012301                     # your coupons that work there
co mcdonalds price 1450123/145012301 920215 9900008139:2   # one of the first, two of the second
co mcdonalds order 1450123/145012301 920215 --collect eat-in --coupon <coupon_id>
co mcdonalds orders
co mcdonalds cancel <order_id> --reason duplicate
co mcdonalds nutrition 巨无霸
```

## Setup

1. Log in at [open.mcd.cn/mcp](https://open.mcd.cn/mcp) and open 控制台 (the console).
2. Activate the token and accept the service rules. Both are for a person to do.
3. Save it: `co env set MCDONALDS_TOKEN <token> --secret`

## Ordering

`price` prints what the order costs and `ways_to_collect`. Give the code of one of those ways to `order` as `--collect`.

`order` works out the price again and prints a preview. With `--yes` it places a real order and prints `pay_at`. **Nothing is paid until a person opens that link and pays.** `co` never pays. When the amount of the order differs from the one worked out just before, the answer says so.

`cancel` also shows a preview until `--yes`. When the connection breaks after an order was sent, the order may exist: `co mcdonalds orders` shows it. Look there before you order again.

## What it does not do

- Delivery, drive-through, group meals and orders for later. An order is for now, collected at the counter.
- Changes to a meal. A set comes with its standard choices.
- Lottery, points and the shop, which McDonald's server also offers.

## Good to know

- All prices are in yuan. McDonald's own server counts the price of a cart in fen, and `co` converts it.
- Names are in Chinese. A Big Mac is 巨无霸.
- `nutrition` passes on the numbers without units, because McDonald's documentation names none. They fit grams, and milligrams for `sodium` and `calcium`.
- McDonald's allows 600 requests a minute for each token.
- Its rules allow personal, non-commercial use of its examples and settings, and give no right to its trademarks. The drawing on our logo wall is not its logo.

Sources: [the server and its rules](https://github.com/M-China/mcd-mcp-server), [every tool with an example answer](https://open.mcd.cn/mcp/doc). Issue [#4240](https://github.com/openonion/connectonion/issues/4240).
