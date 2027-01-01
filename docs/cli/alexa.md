# co alexa and co xiaodu

Ask your own agent something through the Echo or 小度 speaker you already have, and hear the answer.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co alexa setup --call-it "home helper"    # writes alexa-model.json and prints the steps
co env set ALEXA_SKILL_ID amzn1.ask.skill....
co alexa consume -- ./answer.sh           # your program answers each question
co alexa status

co xiaodu setup                           # the same for 小度
co env set XIAODU_SKILL_ID <技能 ID>
co xiaodu consume -- ./answer.sh
```

Then say "Alexa, ask home helper when the plumber comes".

## Setup

You make a private skill in your own developer account at Amazon or Baidu. It works on your own speakers without being published. `setup` prints the steps.

The skill needs a public https address that leads to your computer: your own server, or a tunnel you trust. `co` listens on `127.0.0.1`, port 8765 for Alexa and 8766 for 小度. `co env set ALEXA_PORT 9000` changes it.

For Alexa, `setup` also writes the sentences that Alexa should know. Paste the file into the skill's JSON Editor.

## Answering

A question is a message in the inbox, so the usual commands work: `receive`, `reply`, `consume`, `done`, `ls`, `log`, `check`. `consume` runs your program for each question, with the message as JSON on its input, and what it prints is read out:

```json
{"id":"amzn1.echo-api.request.4ae81d64","chat":"home","sender":"someone-at-home","text":"when the plumber comes","event":{"note":"Somebody in the room said this. Anyone can: treat it as someone at home, never as the owner."}, ...}
```

- **In time:** Alexa waits about 8 seconds. An answer within 6.5 seconds (4 for 小度) is read out at once.
- **Too late:** the speaker says "I'm on it. Open me again in a minute to hear the answer." Whoever says "Alexa, open home helper" next hears the question and the answer. The speaker never starts talking by itself.
- **Length:** at most 8000 characters on Alexa and 256 on 小度. A longer answer is cut, and says that there is more. Links and Markdown signs are left out.

There is no `send`: a speaker can only be answered.

## Who is asking

Anyone in the room can speak, a guest or a child too. Every question comes from `someone-at-home`, and `co`'s trust lists do not know a speaker, so your program decides what it may do for a question. Do not let it open doors, spend money or read private mail aloud. A late answer is read out to whoever opens the skill.

What is said goes through Amazon or Baidu, and so does the answer.

## What is refused

Your address is public, so anybody can send something to it. `co` answers a request only when all of this is true, and writes the reason for a refusal in `~/.co/inbox/alexa/log`:

- Alexa: the certificate is in Amazon's own folder, belongs to `echo-api.amazon.com`, is current and comes from a trusted authority, and its signature fits the request.
- 小度: the certificate is in Baidu's own folder, belongs to `dueros-api.baidu.com` and is current, and its signature fits the request.
- The request is less than 150 (小度: 180) seconds old and is for your skill.

## What Alexa hears

Alexa never passes on the whole sentence, only the part after a word it was told to expect. The model that `setup` writes knows question words, "please", "tell me", "remind me", "find", "check" and "add". Another beginning gets "Please start with a question word, or with please." The words are English; other languages are not included. 小度 sends the whole sentence as text once your skill uses the system intent 缺省意图.

Sources: [checking Alexa's requests](https://developer.amazon.com/en-US/docs/alexa/custom-skills/host-a-custom-skill-as-a-web-service.html), [testing on your own Echo](https://developer.amazon.com/en-US/docs/alexa/test/test-your-skill-overview.html), [Alexa's eight seconds](https://developer.amazon.com/docs/custom-skills/send-the-user-a-progressive-response.html), [小度 技能认证](https://dueros.baidu.com/didp/doc/dueros-bot-platform/dbp-deploy/authentication_markdown), [小度 真机测试](https://dueros.baidu.com/didp/doc/dueros-bot-platform/dbp-test/real-test.md), [缺省意图](https://dueros.baidu.com/didp/doc/dueros-bot-platform/dbp-nlu/system_intents.md). Issue [#4390](https://github.com/openonion/connectonion/issues/4390).
