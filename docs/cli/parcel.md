# co parcel

Track a parcel in China and compare what carriers charge, through Kuaidi100 (快递100), which covers SF Express (顺丰) and most other carriers.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co parcel price 深圳市 北京市 --weight 0.5             # carriers, price, arrival, cheapest first
co parcel track YT1234567890                          # every step so far
co parcel track SF1234567890 --carrier shunfeng       # name the carrier when it is guessed wrong
```

Both commands only read. Neither sends or cancels a parcel.

## Setup

```bash
npm install -g @kuaidi100-user/cli   # Kuaidi100's own command line, Node.js 14 or later
kd100 auth login --open              # for track only: a person signs in on Kuaidi100's page
```

`kd100` keeps the login. `co` reads and stores no key. The package states no licence, so you install it yourself and `co` ships none of its code.

## What each prints

- `price`: `carriers`, each with `name`, its `carrier` code, `price_yuan`, `arrives` and Kuaidi100's own `price_note`. Write the cities in Chinese with 市 at the end. The weight is in kilograms and defaults to 1. The carrier weighs the parcel again when it picks it up, so the final price can differ.
- `track`: `state` in one phrase, then `steps` with a time and what happened, in the order Kuaidi100 sends them. When Kuaidi100 sends no state, `state` is null.
- Both print `read_at`, the time of the answer.

## Limits

- **SF Express** asks for the last four digits of the sender's or receiver's phone. `kd100` has no option for them. When it returns no steps, `co` says so, and the parcel has to be looked up in SF Express's or Kuaidi100's own app.
- A refused sign-in needs `kd100 auth logout` before `kd100 auth login --open`. Without the logout, `kd100` answers that you are already signed in.
- Track only parcels that you send or receive. The steps show where and when a person gets their mail.
- Kuaidi100's agreement counts an agent you authorise as you, and does not allow reselling its answers.

Sources: [Kuaidi100's command line](https://www.npmjs.com/package/@kuaidi100-user/cli), [its user agreement](https://www.kuaidi100.com/about/law.shtml), [the state codes](https://kuaidi100.apifox.cn/apidoc/project-514987/api-8562559). Issue [#4261](https://github.com/openonion/connectonion/issues/4261).
