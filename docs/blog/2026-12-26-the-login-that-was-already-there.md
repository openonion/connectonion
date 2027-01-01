# The login that was already there

*2026-12-26*

"Where is my parcel?" is a daily question in China, and `co` could not answer it. Kuaidi100 (快递100) covers most carriers there and publishes a command line made for agents, `kd100`. So `co parcel` is a thin layer over it.

```bash
co parcel price 深圳市 北京市 --weight 0.5
co parcel track YT1234567890
```

We ran the real `kd100` against a small server of our own that answers in the shapes its guide documents. Then we made that server refuse the saved sign-in.

`kd100` reported the refusal, and the obvious next step was `kd100 auth login`. It answered "当前已登录，无需重复登录": you are already signed in, no need to do it again. It checks that a login is saved, and the server had just turned that login down. An agent following the obvious advice would go round in a circle. `co parcel` now names both steps, `kd100 auth logout` and then the login.

The second thing was a weight. We asked `kd100` for the price of 0 kilograms, and the request that arrived at our server said 1. The program replaces a zero with its default and says nothing. `co parcel price` refuses anything under 0.01 before it asks, and prints the weight next to the prices.

One gap stays open. SF Express wants the last four digits of the sender's or receiver's phone before it shows a route, and `kd100` has no option for them. When no steps come back for an SF number, `co parcel` says that this may be the reason and points to the app.

`co parcel` is experimental. If it gets a parcel wrong, write to aaron@openonion.ai with the command and what it printed, without the tracking number.
