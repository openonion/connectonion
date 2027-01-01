# Asking the price of not going

*2026-12-26*

"Get me a car to the airport" is a sentence people already say to an agent. In China the car is usually a Didi, and Didi runs a server that lets an agent price a trip, call the car, watch the driver come and cancel. `co didi` puts those behind five commands.

Calling a car was the easy half. The preview shows the pickup, the destination, the kind of car and the price, and a real driver sets off only with `--yes`.

Cancelling looked simpler still, until we read how Didi handles the fee. After a driver accepts, a cancellation may cost money. Didi's docs describe a check: send the cancel request with `check_cancel_fee` on, and Didi says what it would charge. We wanted that number in the preview, so a person could see the fee before deciding.

The next line of the docs stopped us. If no fee is due, the same request cancels the ride. A preview built on that check would tell some people their fee and leave the others standing on the pavement with no car.

So the preview of `co didi cancel` contacts nobody. With `--yes` it sends the check, and either way the result is safe to act on. A free ride is cancelled, which is what `--yes` asked for. A ride with a fee is left alone, and the command prints the fee and the line that accepts it:

```bash
co didi cancel <order-id> --yes
co didi cancel <order-id> --yes --accept-fee
```

A read that sometimes writes is easy to miss, because its name says "check". When a provider offers one, we now look for what it does in the good case before putting it in a preview.

`co didi` is experimental. If a ride goes wrong, write to aaron@openonion.ai with the command and what it printed.
