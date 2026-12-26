# The empty list beside the error

*2026-12-26*

AWS, Google Cloud and Azure each have a complete command line, and agents use them well. `co cloud` adds the question that goes across all three: what is running, and what has it cost this month?

The first draft was short. Run the maker's program, read the JSON it prints, shorten it. We tried it with Google's real `gcloud` against a small server on our own machine, and then had that server answer that the database service was switched off.

`gcloud` wrote a clear error. It also printed this, as its JSON answer:

```
[]
```

An empty list is what a project without databases looks like. Only the exit code, 1, told the two apart. A script that saves the output and skips the code would report that there are no databases in a project it was never allowed to look at.

So `co cloud running` has a field for it. What a cloud refused is listed under `not_read` with the cloud's own reason, next to what was found.

The same thought changed the AWS part. The `aws` program looks in one region, the one in your settings. We started a server in Virginia and a database in Ireland on [moto](https://github.com/getmoto/moto), which imitates AWS, with Sydney as our own region. Sydney's answer was correct and empty. `co cloud running aws` asks every region the account has switched on, eight at a time, and prints which ones it asked. All 39 regions that moto knows took 17 seconds.

Costs had a price of their own. AWS charges $0.01 for each question about them, so its answer is kept until the day is over.

`co cloud` is experimental. If it misses a server you are paying for, write to aaron@openonion.ai.
