# The refusal that exited with zero

*2026-12-26*

An agent planning a trip in China had to read web pages, because `co` could search no flights, trains or hotels there. Fliggy (飞猪), Alibaba's travel site, publishes a command line for agents, `flyai`, that works without an account. `co fliggy` runs it:

```bash
co fliggy train 上海 杭州 2027-01-08 --direct --seat "second class"
```

A program that worked exits with 0. That is the usual sign, and the first draft trusted it. We pointed the real `flyai` at a small server of our own and let that server refuse four searches in four ways: a wrong input, a used-up quota, an error in the protocol, and an HTTP 401. `flyai` reported the last two as failures. For the first two it printed the refusal as if it were a result and exited with 0.

So `co fliggy` reads the answer before it believes the exit code. The answer has to carry status 0 and a list of results. Anything else becomes an error that quotes what Fliggy said.

The requests at our server showed a second thing. Every search asked for ten results, a number that `flyai` sets itself, and an answer does not say how many more there are. Ten trains from Beijing to Shanghai can look like the whole day. When ten come back, `co fliggy` says that there may be more and to narrow the search.

Trains come with a warning too. China's railway says it shares its data with no platform, and Fliggy does not say where its train data comes from. Every train answer therefore asks to check the seats on 12306, which sells the same tickets with no service fee.

`co fliggy` is experimental and only searches. If a result differs from the site, write to aaron@openonion.ai with the command and what it printed.
