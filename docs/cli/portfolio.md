# co portfolio

Read your stocks and crypto at Tiger Brokers (老虎), Binance and OKX in one list. It only reads.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co portfolio accounts                       # what is connected, and whether a key can do more than read
co portfolio positions                      # every holding, its value and gain, one total per currency
co portfolio positions --no-amounts         # shares in percent, no sums of money
co portfolio positions --account okx        # one account; repeat --account for more
co portfolio watch BTC --below 80000        # one line when it is true, nothing on stdout when it is not
```

## It cannot trade

No command here places an order, moves money or withdraws. The exchanges are only sent GET requests. Tiger receives every request as a POST to one address, so the command sends it three names and refuses any other: `accounts`, `positions` and `prime_assets`.

A key can do more than this command does, and other programs on your computer could read it. So make a key that can only read:

| Account | The key to make | Settings |
|---|---|---|
| Binance | API Management: leave only **Enable Reading** on | `BINANCE_API_KEY`, `BINANCE_API_SECRET` |
| OKX | API keys: choose only **Read** | `OKX_API_KEY`, `OKX_API_SECRET`, `OKX_PASSPHRASE` |
| Tiger Brokers | Open API page of your account. Tiger's API does not say what a key may do, so treat it as one that can trade | `TIGER_ID`, `TIGER_PRIVATE_KEY` (`private_key_pk1`) |

```bash
co env set BINANCE_API_KEY <key> --secret
```

OKX has separate sites. If you opened the account on `app.okx.com`, run `co env set OKX_SITE us`; on `my.okx.com`, `co env set OKX_SITE eea`.

`co portfolio accounts` asks Binance and OKX what the key may do. If it can also trade or withdraw, the answer lists those rights and how to make a smaller key.

## What you get

```json
{"positions": [{"account": "tiger", "asset": "NVDA", "amount": "0.00773", "value": 1.42, "currency": "USD", "unrealized_gain": 0.42}],
 "totals": {"USD": 1.42}, "read_at": "2026-12-26T06:37:15+00:00", "note": "..."}
```

- One total per currency. Nothing is converted, so no exchange rate is hidden in a number. Binance holdings are valued in USDT, a coin that follows the dollar.
- `value` is `null` when no price was found. That holding is in no total.
- `unrealized_gain` comes from Tiger and OKX. Binance does not give one.
- If one account refuses, the command stops and names it, because a total without it would be wrong. `--account` goes on with the others.

## Watching a price

`watch` checks once. Coinbase's public price is used, in US dollars, and needs no key. Let [`co schedule`](schedule.md) repeat it:

```yaml
- name: bitcoin alert
  every: 15m
  run: "Run `co portfolio watch BTC --below 80000`. If it prints a line on stdout, tell me. Otherwise do nothing."
```

It prints again at every check while the price stays past the limit. It works for coins, not for stocks.

## Limits

- Read: Tiger stocks, options, funds, warrants and cash; the Binance spot wallet; the OKX trading account. Not read: Tiger futures, other Binance wallets, the OKX funding account.
- What an agent reads goes to the model you chose. `--no-amounts` leaves the sums out.
- Each company decides whom it serves, and some countries restrict exchanges abroad. Check the rules where you live.
- These are numbers and no advice to buy or sell.
- Not included yet: Futu (moomoo), Coinbase accounts, and profit since a date.

Sources: [Tiger accounts and positions](https://docs-en.itigerup.com/docs/accounts-java), [Binance request security](https://developers.binance.com/docs/binance-spot-api-docs/rest-api/security), [Binance key permissions](https://developers.binance.com/docs/wallet/account/api-key-permission), [OKX API](https://www.okx.com/docs-v5/en/). Issue [#4350](https://github.com/openonion/connectonion/issues/4350).
