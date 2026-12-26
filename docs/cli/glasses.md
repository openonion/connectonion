# co glasses

Press the button on your glasses, ask about what you see, and hear your own agent's answer in your ear.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co glasses pair --address http://192.168.1.20:8767 --goes-to "my agent, which asks Gemini"
co glasses consume -- ./answer.sh     # your program answers each question
co glasses status
```

For [Mentra Live](https://docs.mentraglass.com/mentra-live/overview) glasses. Mentra's phone app runs small apps made by anyone, so there is no app of ours to install from a store.

## Setup

1. You need Mentra's phone app, signed in and connected to the glasses, and [Bun](https://bun.sh) on your computer.
2. `co glasses pair` writes the small app into a new folder. `--address` is how the phone finds your computer: its own address and port on your Wi-Fi, or a public https address of yours that leads to `http://127.0.0.1:8767`. `--goes-to` names your agent and its model; the glasses say it before the first picture.
3. Start `co glasses consume` or `co glasses listen`.
4. In the new folder: `bun install && bun run dev`. In Mentra's app: Settings, Miniapp Developer Settings, Scan Miniapp QR Code. The phone keeps the app, so stop `bun` afterwards: while it runs, it serves the app and its secret to your Wi-Fi.

The folder holds a secret in `settings.js`. Do not share it. Pairing again makes a new one, and the old app stops working.

## What happens at a press

The glasses say "Yes?", hear one question, say "Taking a picture", take one, and send both to your computer. The answer is spoken. The app asks for up to about ten minutes, so a slow agent is fine.

- The first press only says who gets the question and the picture. It takes none.
- Without a press nothing is heard and nothing is photographed. There is no recording.
- When the camera fails, the question goes without a picture, and the glasses say so.

## Answering

A question is a message in the inbox: `receive`, `reply`, `consume`, `done`, `ls`, `log`, `check`. The picture is a file on your computer:

```json
{"id":"3441711b-...","sender":"near-the-glasses","text":"what can I cook with this tonight?","kind":"image","media":{"path":"/home/you/.co/inbox/glasses/photos/3441711b-....jpg","mime":"image/jpeg","size":524796}, ...}
```

`co` deletes the picture when the answer has been given, and a picture that nobody answered at the first question after a day. To keep one, copy it before answering.

Answers are plain words, at most 1500 characters. Links and Markdown signs are left out.

## Other people

People near you did not agree to be photographed. Tell them, and leave the glasses off where cameras are unwelcome. Each message reminds your agent not to identify anybody. Anyone close by can also be heard, so treat a question as coming from someone near you, and do not let it spend money or open doors.

Mentra's app turns your speech into text, usually on Mentra's servers. The picture goes from the phone to your computer, and from there to whichever model your agent uses.

## Limits

Mentra's kit is in beta and may change. English sentences only. Ray-Ban Meta, Oakley Meta, Rokid, Even Realities and Brilliant Labs glasses are not included: Meta's kit needs a phone app of our own.

Sources: [how Mentra apps work](https://docs.mentraglass.com/app-devs/getting-started/overview), [loading one on a phone](https://docs.mentraglass.com/app-devs/getting-started/quickstart), [what an app can use](https://docs.mentraglass.com/app-devs/core-concepts/two-layer-architecture), [Meta's questions and answers](https://developers.meta.com/wearables/faq/). Issue [#4348](https://github.com/openonion/connectonion/issues/4348).
