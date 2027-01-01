# co fliggy

Search flights, trains and hotels in China on Fliggy (飞猪), Alibaba's travel site, with prices and booking links.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co fliggy train 上海 杭州 2027-01-08 --direct --seat "second class" --max-price 100
co fliggy train 北京 上海 2027-01-08 --number G1
co fliggy flight 北京 上海 2027-01-08 --sort cheapest
co fliggy flight 上海 东京 2027-01-08 --back 2027-01-12 --direct
co fliggy hotel 上海 --from 2027-01-08 --to 2027-01-10 --near 外滩 --stars 4
```

It only searches. It never books or pays: a person does that on the Fliggy page behind `book_at`. City names work in Chinese or English.

## Setup

```bash
npm install -g @fly-ai/flyai-cli   # Fliggy's own command line, Node.js 18 or later
```

No sign-in and no key are needed. Fliggy says a key gives better results. Get one at [open.fly.ai](https://open.fly.ai/) and save it:

```bash
co env set FLYAI_API_KEY <key> --secret
```

## What each prints

- `flight` and `train`: `results`, each with `price_one_adult`, the `ways` (one there, one back for a return ticket) with their `legs`, and `book_at`. Times are local to each airport or station.
- `hotel`: `results`, each with `price_one_night`, `stars`, `score`, `address`, what it is `near`, and `book_at`.
- All print `read_at`, the time of the answer, because prices move. `fliggy_says` is a message Fliggy adds to its answers.

## Limits

- **Ten results at most.** Fliggy's command line always asks for ten, and the answer does not say how many more exist. `note` says so when ten came back. Narrow the search, or change `--sort`, to see others.
- **Trains:** 12306, the railway's own site, says it works with no other platform and gives its data to none. Fliggy does not say where its train data comes from. Check seats and price on 12306.cn before you rely on them. It sells the same tickets with no service fee.
- An empty answer without a key does not prove there is nothing.
- `flyai` sends Fliggy a random device number and a few facts about the computer (system, number of processor cores, language, time zone) with each search, as its README explains.

Sources: [Fliggy's command line](https://github.com/alibaba-flyai/flyai-skill), [its npm package](https://www.npmjs.com/package/@fly-ai/flyai-cli), [the railway's statement of January 2026](https://www.thepaper.cn/newsDetail_forward_32488384). Issue [#4241](https://github.com/openonion/connectonion/issues/4241), which also plans Ctrip (携程).
