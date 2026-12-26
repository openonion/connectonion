# The car park with two clocks

*2026-12-26*

The station car park is full at 8:10, and you find out at 8:12. New South Wales publishes live counts for its commuter car parks, so an agent could look before you leave. `co maps parking show "Tallawong"` does that.

The count itself is one subtraction, spots minus cars. How old the count is took longer. The guide of the Car Park API prints one sample record, and that record has two clocks. `MessageDate` says 11:08:35. `time` is 785808515, in seconds since the year 2000, which comes out as 00:08:35 on the same day.

Both are right. The first is a clock in Sydney in summer, eleven hours ahead of the second, and the record does not say so. Read as UTC, a count from four minutes ago lies in the future. A count from last night looks fresh.

That matters because counters stop. In November 2024 one of Tallawong's car parks lost power on a Saturday afternoon, and somebody on the state's data forum noticed that its time stood still at 16:37. The number of free spaces was still in the feed. So `co` reads the time as Sydney's, and says "not known" when the count is more than an hour old:

```
not known: the last count is 16 hours old (247 of 397 free then)
```

Past days get one more check. The same forum tells of a counter that stood at 800 cars for at least a month while its clock went on. When a day's count never changes, `co maps parking usual` calls it stuck. It would otherwise report a car park that was full at midnight, every night.

`co maps parking` is experimental. If it sends you to a full car park, write to aaron@openonion.ai with the command and the time.
