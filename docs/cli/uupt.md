# co uupt

Send a [UU Paotui (UU跑腿)](https://open.uupt.com) courier from one address to another in mainland China, and see the price first.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co uupt quote --from "金水区农业路1号" --to "二七区德化街100号" --city 郑州市
co uupt order --from "金水区农业路1号" --to "二七区德化街100号" --city 郑州市 --phone 13800138000
co uupt track ORDER_CODE
co uupt cancel ORDER_CODE --reason "Plans changed"
```

`order` prints a preview with the price, both addresses and the phone number. To send the courier, repeat it with `--yes` and the highest price you accept:

```bash
co uupt order ... --most 12.50 --yes
```

It asks for the price again right before ordering, and stops if it is now over `--most`.

## Setup

Create an app at open.uupt.com and save its three values:

```bash
co env set UUPT_APP_ID <id> --secret
co env set UUPT_APP_SECRET <secret> --secret
co env set UUPT_OPEN_ID <open id> --secret
```

An order is paid from the balance of that account.

## Good to know

- `--city` is the full Chinese name, ending in 市.
- `--phone` is the person who receives it. UU's interface takes no note, so whoever hands the parcel over must know what goes.
- `track` prints UU's own answers, with its number for the state of the order.
- UU says what a cancellation costs only once it is done: `deductFee`, in 分 (100 分 are 1 yuan).
- If the answer to an order gets lost, look in the UU跑腿 app before ordering again.

Not included: queueing, buying things and other help without a delivery (帮帮), and paying by QR code when the balance is short.

Sources: [UU's own client for agents](https://pypi.org/project/uupt-mcp-server/), whose calls and signature this follows. Issue: #4323. Elsewhere, see [co rentahuman](rentahuman.md).
